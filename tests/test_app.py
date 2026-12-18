"""End-to-end UI flows driven through pen events, like a person would."""

from datetime import date, datetime, timedelta

import pytest

from inkling.app import App
from inkling.config import Settings
from inkling.display.base import Mode
from inkling.display.png import PngDisplay
from inkling.input.events import PenEvent, PenPhase, Quit, Swipe
from inkling.model import Calendar, Event
from inkling.recognize.base import LineResult, Recognition, RecognitionError
from inkling.recognize.fake import ScriptedRecognizer
from inkling.store import EventStore
from inkling.ui.state import Tool, View

from .conftest import TODAY, TZ


class FakeSync:
    def __init__(self):
        self.requests = 0
        self.version = 0

    def request(self):
        self.requests += 1

    def status_text(self, tz):
        return "Synced 9:02 AM"


def make_app(clock, answers=(), auto=1.5, background=False, sync=None):
    s = Settings(auto_convert_seconds=auto)
    store = EventStore()
    store.upsert_calendar(Calendar("me@example.com", "Me", primary=True))
    disp = PngDisplay(s.width, s.height)
    app = App(s, store, disp, ScriptedRecognizer(answers), sync=sync, clock=clock,
              today=lambda: TODAY, background=background)
    app.tz = TZ
    app.render(Mode.FULL)
    return app


def tap_hit(app, action, arg=None):
    for h in app.hits:
        if h.action == action and (arg is None or h.arg == arg):
            x0, y0, x1, y1 = h.rect
            tap_at(app, (x0 + x1) / 2, (y0 + y1) / 2)
            app.tick()
            return
    raise AssertionError(f"no {action} {arg} on screen; have {[(h.action, h.arg) for h in app.hits]}")


def tap_at(app, x, y):
    t = app.clock()
    app.handle(PenEvent(PenPhase.DOWN, x, y, 0.5, t))
    app.handle(PenEvent(PenPhase.UP, x + 2, y + 1, 0.0, t + 0.05))


def write(app, x=700, y=330, width=400, clock=None):
    t = app.clock()
    app.handle(PenEvent(PenPhase.DOWN, x, y, 0.5, t))
    for i in range(1, 20):
        app.handle(PenEvent(PenPhase.MOVE, x + width * i / 19, y - 30 * (i % 2), 0.6, t + i * 0.01))
    app.handle(PenEvent(PenPhase.UP, x + width, y, 0.0, t + 0.2))


def test_starts_on_month_with_toggle_and_navigation(clock):
    app = make_app(clock)
    assert app.state.view == View.MONTH and app.state.cursor == TODAY
    tap_hit(app, "next")
    assert (app.state.cursor.year, app.state.cursor.month) == (2027, 1)
    tap_hit(app, "prev")
    tap_hit(app, "prev")
    assert app.state.cursor.month == 11
    tap_hit(app, "today")
    assert app.state.cursor == TODAY
    tap_hit(app, "view", View.WEEK)
    assert app.state.view == View.WEEK
    tap_hit(app, "next")
    assert app.state.cursor == TODAY + timedelta(days=7)
    app.handle(Swipe(400, 0, 0))  # finger moves right = previous week
    app.tick()
    assert app.state.cursor == TODAY


def test_pen_swipe_on_month_changes_month(clock):
    app = make_app(clock)
    t = clock()
    app.handle(PenEvent(PenPhase.DOWN, 1500, 700, 0.5, t))
    app.handle(PenEvent(PenPhase.MOVE, 1100, 710, 0.5, t + 0.1))
    app.handle(PenEvent(PenPhase.UP, 1000, 710, 0.0, t + 0.2))
    app.tick()
    assert app.state.cursor.month == 1


def test_write_convert_review_save_flow(clock):
    sync = FakeSync()
    app = make_app(clock, ["Dentist 3pm\nbring insurance card"], sync=sync)
    tap_hit(app, "open_day", date(2026, 12, 17))
    assert app.state.view == View.DAY and app.state.cursor == date(2026, 12, 17)
    write(app)
    assert len(app.ink.strokes) == 1
    assert app.display.pen_patches > 5  # live ink went straight to the panel
    tap_hit(app, "convert")
    assert app.state.view == View.REVIEW
    dr = app.state.draft
    assert dr.title == "Dentist" and dr.notes == "bring insurance card"
    assert dr.start == datetime(2026, 12, 17, 15, tzinfo=TZ) and not dr.all_day
    assert dr.end == dr.start  # just a start time, no length
    tap_hit(app, "shift", 30)
    tap_hit(app, "resize", 30)
    assert dr.start.hour == 15 and dr.start.minute == 30
    assert dr.end - dr.start == timedelta(minutes=30)
    tap_hit(app, "resize", -30)
    tap_hit(app, "resize", -30)
    assert dr.end == dr.start  # can't go below no length
    tap_hit(app, "save")
    assert app.state.view == View.MONTH
    assert app.ink.empty  # handwriting cleared
    evs = app.store.on_day(date(2026, 12, 17), TZ)
    assert [e.title for e in evs] == ["Dentist"]
    assert evs[0].calendar_id == "me@example.com" and evs[0].dirty
    assert sync.requests == 1
    assert app.state.status == "Synced 9:02 AM"


def test_auto_convert_after_pen_lifted(clock):
    app = make_app(clock, ["Gym 6pm"], auto=1.5)
    tap_hit(app, "open_day", date(2026, 12, 18))
    write(app)
    clock.advance(0.5)
    app.tick()
    assert app.state.view == View.DAY  # too soon
    clock.advance(1.5)
    app.tick()
    assert app.state.view == View.REVIEW
    assert app.state.draft.title == "Gym" and app.state.draft.start.hour == 18


def test_background_recognition_shows_busy_then_review(clock):
    app = make_app(clock, ["Haircut 10am"], background=True)
    tap_hit(app, "open_day", date(2026, 12, 18))
    write(app)
    tap_hit(app, "convert")
    app.wait_idle()
    assert app.state.view == View.REVIEW and app.state.busy == ""


def test_alternates_and_word_fix(clock):
    rec = Recognition((LineResult("Dent list 3pm", 0.5, ("Dentist 3pm",),
                                  {"list": ("list", "lisp")}),), "x")
    app = make_app(clock, [rec])
    tap_hit(app, "open_day", date(2026, 12, 17))
    write(app)
    tap_hit(app, "convert")
    assert app.state.draft.title == "Dent list"
    tap_hit(app, "pick_title", "Dentist")
    assert app.state.draft.title == "Dentist"
    assert "Dent list" in app.state.draft.title_alternates


def test_no_time_means_all_day_and_toggle(clock):
    app = make_app(clock, ["Mia's birthday"])
    tap_hit(app, "open_day", date(2026, 12, 4))
    write(app)
    tap_hit(app, "convert")
    dr = app.state.draft
    assert dr.all_day
    tap_hit(app, "toggle_all_day")
    assert not dr.all_day and dr.start.hour == 9
    tap_hit(app, "toggle_all_day")
    assert dr.all_day


def test_discard_and_back_to_writing(clock):
    app = make_app(clock, ["One 1pm", "Two 2pm"])
    tap_hit(app, "open_day", date(2026, 12, 17))
    write(app)
    tap_hit(app, "convert")
    tap_hit(app, "rewrite")
    assert app.state.view == View.DAY and not app.ink.empty  # ink kept to fix
    tap_hit(app, "convert")
    assert app.state.draft.title == "Two"
    tap_hit(app, "discard")
    assert app.state.view == View.DAY and app.ink.empty
    assert app.store.on_day(date(2026, 12, 17), TZ) == []


def test_eraser_undo_clear(clock):
    app = make_app(clock)
    tap_hit(app, "open_day", date(2026, 12, 17))
    write(app, y=330)
    write(app, y=500)
    assert len(app.ink.strokes) == 2
    tap_hit(app, "tool", Tool.ERASER)
    t = clock()
    app.handle(PenEvent(PenPhase.DOWN, 700, 500, 0.5, t))
    app.handle(PenEvent(PenPhase.UP, 700, 500, 0.0, t + 0.1))
    assert len(app.ink.strokes) == 1
    tap_hit(app, "undo")
    assert len(app.ink.strokes) == 2
    tap_hit(app, "clear")
    assert app.ink.empty


def test_cannot_leave_day_with_unconverted_ink(clock):
    app = make_app(clock, auto=0)
    tap_hit(app, "open_day", date(2026, 12, 17))
    write(app)
    tap_hit(app, "next")
    assert app.state.cursor == date(2026, 12, 17)
    assert "Convert or clear" in app.state.message
    tap_hit(app, "back")
    assert app.state.view == View.DAY


def test_edit_and_delete_existing_event(clock):
    app = make_app(clock)
    s = datetime(2026, 12, 17, 12, tzinfo=TZ)
    e = app.store.upsert(Event("Lunch", s, s + timedelta(hours=1), calendar_id="me@example.com"))
    tap_hit(app, "open_day", date(2026, 12, 17))
    tap_hit(app, "edit_event", e.id)
    assert app.state.view == View.REVIEW and app.state.draft.editing_id == e.id
    tap_hit(app, "shift", 30)
    tap_hit(app, "save")
    assert app.store.get(e.id).start.minute == 30
    tap_hit(app, "open_day", date(2026, 12, 17))
    tap_hit(app, "edit_event", e.id)
    tap_hit(app, "delete")
    assert app.store.on_day(date(2026, 12, 17), TZ) == []


def test_rewrite_existing_event_title(clock):
    app = make_app(clock, ["Lunch with Sam 12pm"])
    s = datetime(2026, 12, 17, 12, tzinfo=TZ)
    e = app.store.upsert(Event("Lunch", s, s + timedelta(hours=1)))
    tap_hit(app, "open_day", date(2026, 12, 17))
    tap_hit(app, "edit_event", e.id)
    tap_hit(app, "rewrite")
    write(app)
    tap_hit(app, "convert")
    assert app.state.draft.editing_id == e.id
    tap_hit(app, "save")
    assert app.store.get(e.id).title == "Lunch with Sam"
    assert len(app.store.all()) == 1


def test_read_only_events_cannot_be_opened(clock):
    app = make_app(clock)
    s = datetime(2026, 12, 25, tzinfo=TZ)
    app.store.upsert(Event("Christmas", s, s + timedelta(days=1), all_day=True, read_only=True))
    tap_hit(app, "open_day", date(2026, 12, 25))
    assert not [h for h in app.hits if h.action == "edit_event"]


def test_recognition_error_is_shown_not_raised(clock):
    class Broken:
        name = "broken"

        def available(self):
            return True

        def recognize(self, page):
            raise RecognitionError("Cloud recognition failed: offline")

    app = make_app(clock)
    app.recognizer = Broken()
    tap_hit(app, "open_day", date(2026, 12, 17))
    write(app)
    tap_hit(app, "convert")
    assert app.state.view == View.DAY and "offline" in app.state.message
    assert not app.ink.empty  # nothing lost
    clock.advance(10)
    app.settings.auto_convert_seconds = 0
    app.tick()
    assert app.state.message == ""


def test_quit(clock):
    app = make_app(clock)
    app.handle(Quit())
    assert not app.running


@pytest.mark.parametrize("month", range(1, 13))
def test_every_month_renders(clock, month):
    app = make_app(clock)
    app.state.cursor = date(2027, month, 1)
    app.render()
    assert sum(1 for h in app.hits if h.action == "open_day") in (35, 42, 28)


def test_event_with_no_length_saves_and_lists_its_time(clock):
    from inkling.ui import screens

    app = make_app(clock, ["Call mom 3pm"])
    tap_hit(app, "open_day", date(2026, 12, 17))
    write(app)
    tap_hit(app, "convert")
    tap_hit(app, "save")
    [ev] = app.store.on_day(date(2026, 12, 17), TZ)
    assert ev.end == ev.start and screens.when_text(ev, TZ) == "3:00 PM"
    # Also found by a query that starts exactly at its time.
    assert app.store.between(ev.start, ev.start + timedelta(minutes=1)) == [ev]
    tap_hit(app, "open_day", date(2026, 12, 17))
    app.render()


def test_multi_day_vacation_from_writing(clock):
    app = make_app(clock, ["Vacation Dec 20-27"])
    tap_hit(app, "open_day", date(2026, 12, 17))
    write(app)
    tap_hit(app, "convert")
    dr = app.state.draft
    assert dr.all_day and dr.title == "Vacation" and dr.day == date(2026, 12, 20)
    assert (dr.end - dr.start).days == 8
    tap_hit(app, "save")
    for d in (date(2026, 12, 20), date(2026, 12, 24), date(2026, 12, 27)):
        assert [e.title for e in app.store.on_day(d, TZ)] == ["Vacation"]
    assert app.store.on_day(date(2026, 12, 28), TZ) == []
    app.render()  # month with a bar across two week rows
    app.state.view = View.WEEK
    app.state.cursor = date(2026, 12, 22)
    app.render()


def test_more_days_turns_an_all_day_event_into_a_span(clock):
    app = make_app(clock, ["Grandma visiting"])
    tap_hit(app, "open_day", date(2026, 12, 4))
    write(app)
    tap_hit(app, "convert")
    dr = app.state.draft
    tap_hit(app, "resize", 1)
    tap_hit(app, "resize", 1)
    assert (dr.end - dr.start).days == 3
    tap_hit(app, "shift", 1)
    assert dr.start.date() == date(2026, 12, 5) and dr.day == date(2026, 12, 5)
    tap_hit(app, "resize", -1)
    tap_hit(app, "resize", -1)
    tap_hit(app, "resize", -1)
    assert (dr.end - dr.start).days == 1  # never below one day
    tap_hit(app, "resize", 1)
    tap_hit(app, "save")
    assert [e.title for e in app.store.on_day(date(2026, 12, 6), TZ)] == ["Grandma visiting"]


def test_month_bars_lanes_and_overflow():
    from inkling.ui import screens

    def ev(title, d0, d1, all_day=True):
        return Event(title, datetime(2026, 12, d0, tzinfo=TZ), datetime(2026, 12, d1, tzinfo=TZ), all_day=all_day)

    days = [date(2026, 12, 13) + timedelta(days=i) for i in range(7)]  # Sun 13 .. Sat 19
    a = ev("Vacation", 15, 22)       # Tue 15 .. Mon 21: runs past this row
    b = ev("Conference", 16, 18)     # Wed 16 .. Thu 17: overlaps a, so a second lane
    c = ev("Trip", 18, 20)           # Fri 18 .. Sat 19: fits next to b
    one = ev("Pay rent", 14, 15)     # one day: not a bar
    by_day = screens.group_by_day([a, b, c, one], days, TZ)
    placed = {e.title: (c0, c1, lane, s, en) for e, c0, c1, lane, s, en in screens.place_spans(by_day, days, TZ)}
    assert placed == {"Vacation": (2, 6, 0, True, False), "Conference": (3, 4, 1, True, True),
                      "Trip": (5, 6, 1, True, True)}
    # Overnight party is not a bar; a 2-day timed conference is.
    party = Event("Party", datetime(2026, 12, 18, 21, tzinfo=TZ), datetime(2026, 12, 19, 1, tzinfo=TZ))
    conf = Event("Summit", datetime(2026, 12, 14, 9, tzinfo=TZ), datetime(2026, 12, 16, 17, tzinfo=TZ))
    assert screens.span_days(party, TZ) is None
    assert screens.span_days(conf, TZ) == (date(2026, 12, 14), date(2026, 12, 16))
    assert screens.when_text(a, TZ) == "All day · Dec 15 – 21"
