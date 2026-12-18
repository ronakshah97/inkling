"""The calendar app: state, gestures, screens and refreshes.

The App knows nothing about pygame, evdev or Google. It is driven by
``handle(event)`` and ``tick()`` and draws through a Display, so the same
code runs in the simulator, on the real panel and in tests.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timedelta
from typing import Callable

from PIL import ImageDraw

from .config import Settings
from .display.base import Display, Mode
from .display.refresh import RefreshPlanner
from .ink import InkPage, Point, Stroke, pen_width
from .input.events import InputEvent, PenEvent, PenPhase, Quit, Swipe, Tap
from .model import Event
from .recognize.base import Recognition, RecognitionError, Recognizer
from .store import EventStore
from .timeparse import parse_event_text
from .ui import screens
from .ui.state import Draft, Hit, Tool, UIState, View
from .ui.theme import Scale

log = logging.getLogger(__name__)

TAP_SLOP = 24       # px of movement still counted as a tap
SWIPE_MIN = 220     # px of horizontal movement for a swipe


class App:
    def __init__(self, settings: Settings, store: EventStore, display: Display,
                 recognizer: Recognizer | None, sync=None,
                 clock: Callable[[], float] = time.monotonic,
                 today: Callable[[], date] | None = None,
                 background: bool = True):
        self.settings = settings
        self.store = store
        self.display = display
        self.recognizer = recognizer
        self.sync = sync
        self.clock = clock
        self.tz = settings.tz
        self._today = today or (lambda: datetime.now(self.tz).date())
        self.background = background
        self.sc = Scale(settings.width, settings.height)
        self.planner = RefreshPlanner(settings.width, settings.height,
                                      full_every=settings.full_refresh_every)
        t = self._today()
        self.state = UIState(view=View.MONTH, cursor=t, today=t)
        self.ink = InkPage()
        self.hits: list[Hit] = []
        self.running = True
        self._gesture: tuple[float, float, float] | None = None
        self._inking = False
        self._erasing = False
        self._last_pen: PenEvent | None = None
        self._recog_thread: threading.Thread | None = None
        self._recog_result: Recognition | Exception | None = None
        self._needs_render = True
        self._next_mode = Mode.FULL
        self._message_until = 0.0
        self._last_sync_version = -1
        self.renders = 0

    # ------------------------------------------------------------------ render
    def render(self, mode: Mode | None = None) -> None:
        st = self.state
        st.today = self._today()
        if self.sync is not None:
            st.status = self.sync.status_text(self.tz)
        sc = self.sc
        ws = self.settings.week_start_index
        if st.view == View.MONTH:
            weeks = screens.month_grid(st.cursor.year, st.cursor.month, ws)
            days = [d for w in weeks for d in w]
            evs = self._events_between(days[0], days[-1] + timedelta(days=1))
            img, hits = screens.render_month(sc, st, screens.group_by_day(evs, days, self.tz), ws, self.tz)
        elif st.view == View.WEEK:
            start = screens.week_start_of(st.cursor, ws)
            days = [start + timedelta(days=i) for i in range(7)]
            evs = self._events_between(days[0], days[-1] + timedelta(days=1))
            img, hits = screens.render_week(sc, st, screens.group_by_day(evs, days, self.tz), ws, self.tz)
        elif st.view == View.DAY:
            evs = self.store.on_day(st.cursor, self.tz)
            img, hits = screens.render_day(sc, st, evs, self.ink, self.settings.auto_convert_seconds)
        else:
            assert st.draft is not None
            img, hits = screens.render_review(sc, st, st.draft, self.ink)
        self.hits = hits
        frame, updates = self.planner.plan(img, mode or self._next_mode)
        if updates:
            self.display.show(frame, updates)
        self.renders += 1
        self._needs_render = False
        self._next_mode = Mode.QUALITY

    def _events_between(self, d0: date, d1: date) -> list[Event]:
        s = datetime(d0.year, d0.month, d0.day, tzinfo=self.tz)
        e = datetime(d1.year, d1.month, d1.day, tzinfo=self.tz)
        return self.store.between(s, e)

    def invalidate(self, mode: Mode = Mode.QUALITY) -> None:
        self._needs_render = True
        self._next_mode = mode

    # ------------------------------------------------------------------ input
    def handle(self, ev: InputEvent) -> None:
        if isinstance(ev, Quit):
            self.running = False
        elif isinstance(ev, Swipe):
            if self.state.view in (View.MONTH, View.WEEK, View.DAY) and not self.ink.strokes:
                self.do("prev" if ev.dx > 0 else "next")
        elif isinstance(ev, Tap):
            self.tap(ev.x, ev.y)
        elif isinstance(ev, PenEvent):
            self._pen(ev)

    def _in_canvas(self, x: float, y: float) -> bool:
        if self.state.view != View.DAY or self.state.busy:
            return False
        x0, y0, x1, y1 = screens.day_layout(self.sc)["canvas"]
        return x0 <= x < x1 and y0 <= y < y1

    def _pen(self, ev: PenEvent) -> None:
        if ev.phase == PenPhase.DOWN:
            if self._in_canvas(ev.x, ev.y):
                erase = ev.eraser or self.state.tool == Tool.ERASER
                if erase:
                    self._erasing = True
                    self._erase(ev.x, ev.y)
                else:
                    self._inking = True
                    self.ink.pen_down(Point(ev.x, ev.y, ev.pressure, ev.t))
                    self._echo(None, ev)
            else:
                self._gesture = (ev.x, ev.y, ev.t)
            self._last_pen = ev
        elif ev.phase == PenPhase.MOVE:
            if self._inking:
                self.ink.pen_move(Point(ev.x, ev.y, ev.pressure, ev.t))
                self._echo(self._last_pen, ev)
            elif self._erasing:
                self._erase(ev.x, ev.y)
            self._last_pen = ev
        elif ev.phase == PenPhase.UP:
            if self._inking:
                self.ink.pen_up(Point(ev.x, ev.y, self._last_pen.pressure if self._last_pen else 0.5, ev.t))
                self._inking = False
            elif self._erasing:
                self._erasing = False
            elif self._gesture is not None:
                gx, gy, _ = self._gesture
                dx, dy = ev.x - gx, ev.y - gy
                if abs(dx) <= TAP_SLOP and abs(dy) <= TAP_SLOP:
                    self.tap(gx, gy)
                elif abs(dx) >= SWIPE_MIN and abs(dx) > 2 * abs(dy):
                    self.handle(Swipe(dx, dy, ev.t))
                self._gesture = None
            self._last_pen = None

    def _echo(self, a: PenEvent | None, b: PenEvent) -> None:
        """Draw fresh ink straight to the panel (the fast pen path)."""
        a = a or b
        w = pen_width((a.pressure + b.pressure) / 2)
        pad = int(w) + 2
        x0 = int(min(a.x, b.x)) - pad
        y0 = int(min(a.y, b.y)) - pad
        x1 = int(max(a.x, b.x)) + pad + 1
        y1 = int(max(a.y, b.y)) + pad + 1
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(self.sc.width, x1), min(self.sc.height, y1)
        cur = self.planner.current
        if cur is None or x1 <= x0 or y1 <= y0:
            return
        d = ImageDraw.Draw(cur)
        d.line([a.x, a.y, b.x, b.y], fill=0, width=max(1, round(w)))
        r = w / 2
        d.ellipse([b.x - r, b.y - r, b.x + r, b.y + r], fill=0)
        rect = (x0, y0, x1, y1)
        self.display.draw_pen(cur.crop(rect), rect)

    def _erase(self, x: float, y: float) -> None:
        if self.ink.erase_at(x, y, radius=22):
            self.invalidate(Mode.FAST)

    def tap(self, x: float, y: float) -> None:
        if self.state.busy:
            return
        for h in reversed(self.hits):
            if h.contains(x, y):
                self.do(h.action, h.arg)
                return

    # ------------------------------------------------------------------ actions
    def _say(self, msg: str, seconds: float = 4.0) -> None:
        self.state.message = msg
        self._message_until = self.clock() + seconds
        self.invalidate()

    def do(self, action: str, arg=None) -> None:
        st = self.state
        log.debug("action %s %r", action, arg)
        if action in ("prev", "next"):
            step = -1 if action == "prev" else 1
            if st.view == View.DAY and not self.ink.empty:
                self._say("Convert or clear your writing first")
                return
            if st.view == View.MONTH:
                y, m = st.cursor.year, st.cursor.month + step
                y, m = (y - 1, 12) if m < 1 else (y + 1, 1) if m > 12 else (y, m)
                st.cursor = date(y, m, 1)
            elif st.view == View.WEEK:
                st.cursor += timedelta(days=7 * step)
            elif st.view == View.DAY:
                st.cursor += timedelta(days=step)
            self.invalidate(Mode.QUALITY)
        elif action == "today":
            st.cursor = self._today()
            self.invalidate()
        elif action == "view":
            if st.view != arg:
                if arg == View.MONTH and st.view == View.WEEK:
                    pass  # keep cursor in the same month
                st.view = arg
                self.invalidate(Mode.FULL)
        elif action == "open_day":
            st.back_view = st.view if st.view in (View.MONTH, View.WEEK) else st.back_view
            st.cursor = arg
            st.view = View.DAY
            st.tool = Tool.PEN
            self.invalidate(Mode.FULL)
        elif action == "back":
            if not self.ink.empty:
                self._say("Convert or clear your writing first")
                return
            st.view = st.back_view
            st.draft = None
            self.invalidate(Mode.FULL)
        elif action == "tool":
            st.tool = arg
            self.invalidate(Mode.FAST)
        elif action == "undo":
            if self.ink.undo():
                self.invalidate(Mode.FAST)
        elif action == "clear":
            self.ink.clear()
            self.invalidate(Mode.QUALITY)
        elif action == "convert":
            self.convert()
        elif action == "edit_event":
            ev = self.store.get(arg)
            if ev is None:
                return
            st.draft = Draft(day=ev.start.astimezone(self.tz).date(), title=ev.title, start=ev.start, end=ev.end,
                             all_day=ev.all_day, notes=ev.notes, editing_id=ev.id,
                             calendar_id=ev.calendar_id)
            st.view = View.REVIEW
            self.invalidate(Mode.FULL)
        elif action == "rewrite":
            st.view = View.DAY
            self.invalidate(Mode.FULL)
        elif action == "pick_title" and st.draft:
            old = st.draft.title
            st.draft.title = arg
            st.draft.title_alternates = [old] + [a for a in st.draft.title_alternates if a not in (arg, old)]
            self.invalidate()
        elif action == "replace_word" and st.draft:
            word, new = arg
            st.draft.title = st.draft.title.replace(word, new)
            st.draft.notes = st.draft.notes.replace(word, new)
            st.draft.uncertain.pop(word, None)
            self.invalidate()
        elif action == "shift" and st.draft:
            dr = st.draft
            # All-day events move by whole days; timed ones by `arg` minutes.
            delta = timedelta(days=1 if arg > 0 else -1) if dr.all_day else timedelta(minutes=arg)
            dr.start += delta
            dr.end += delta
            dr.day = dr.start.date()
            self.invalidate()
        elif action == "resize" and st.draft:
            dr = st.draft
            if dr.all_day:
                new_end = dr.end + timedelta(days=1 if arg > 0 else -1)
                if new_end - dr.start >= timedelta(days=1):
                    dr.end = new_end
            else:
                # Shorter down to no length at all (just a start time).
                dr.end = max(dr.start, dr.end + timedelta(minutes=arg))
            self.invalidate()
        elif action == "toggle_all_day" and st.draft:
            dr = st.draft
            midnight = datetime(dr.day.year, dr.day.month, dr.day.day, tzinfo=self.tz)
            if dr.all_day:
                dr.all_day = False
                dr.start = midnight + timedelta(hours=9)
                dr.end = dr.start + timedelta(minutes=self.settings.default_event_minutes)
            else:
                days = max(1, (dr.end.date() - dr.start.date()).days + (1 if dr.end.time() != dr.end.time().min else 0))
                dr.all_day = True
                dr.start, dr.end = midnight, midnight + timedelta(days=days)
            self.invalidate()
        elif action == "save":
            self.save_draft()
        elif action == "discard":
            self.ink.wipe()
            st.draft = None
            st.view = View.DAY
            self.invalidate(Mode.FULL)
        elif action == "delete" and st.draft and st.draft.editing_id:
            self.store.delete(st.draft.editing_id)
            st.draft = None
            self.ink.wipe()
            st.view = View.DAY
            self._request_sync()
            self.invalidate(Mode.FULL)

    # ------------------------------------------------------------------ recognition
    def convert(self) -> None:
        if self.ink.empty or self.state.busy or self.recognizer is None:
            if self.recognizer is None and not self.ink.empty:
                self._say("No handwriting recognizer is set up")
            return
        self.state.busy = "Converting…"
        self.invalidate(Mode.FAST)
        page = InkPage()
        page.strokes = [Stroke(list(s.points)) for s in self.ink.strokes]

        def work():
            try:
                self._recog_result = self.recognizer.recognize(page)
            except Exception as e:  # surfaced to the person, never crashes the UI
                self._recog_result = e

        self._recog_result = None
        if self.background:
            self._recog_thread = threading.Thread(target=work, name="recognize", daemon=True)
            self._recog_thread.start()
        else:
            work()
            self._finish_recognition()

    def _finish_recognition(self) -> None:
        res, self._recog_result, self._recog_thread = self._recog_result, None, None
        st = self.state
        st.busy = ""
        if isinstance(res, Exception) or res is None:
            msg = str(res) if isinstance(res, RecognitionError) else "Couldn't read that. Try again?"
            log.warning("recognition failed: %r", res)
            self._say(msg)
            return
        text = res.text.strip()
        if not text:
            self._say("Couldn't read that. Try writing a little larger?")
            return
        p = parse_event_text(text, st.cursor, self.tz,
                             timedelta(minutes=self.settings.default_event_minutes))
        first = res.lines[0]
        alts = []
        for a in first.alternates:
            pa = parse_event_text(a, st.cursor, self.tz).title
            if pa and pa != p.title and pa not in alts:
                alts.append(pa)
        uncertain = {}
        for ln in res.lines:
            for w, ws in ln.uncertain_words.items():
                if ws and (w in p.title or w in p.notes):
                    uncertain[w] = ws
        editing = st.draft.editing_id if st.draft and st.view == View.DAY else None
        st.draft = Draft(day=p.start.date(), title=p.title, start=p.start, end=p.end,
                         all_day=p.all_day, notes=p.notes, title_alternates=alts,
                         uncertain=uncertain, engine=res.engine, confidence=res.confidence,
                         editing_id=editing,
                         calendar_id=st.draft.calendar_id if editing and st.draft else None)
        st.view = View.REVIEW
        self.invalidate(Mode.FULL)

    def wait_idle(self, timeout: float = 10.0) -> None:
        """Block until recognition finishes (tests)."""
        if self._recog_thread is not None:
            self._recog_thread.join(timeout)
        self.tick()

    # ------------------------------------------------------------------ saving
    def save_draft(self) -> None:
        st = self.state
        dr = st.draft
        if dr is None:
            return
        title = dr.title.strip() or "New event"
        if dr.editing_id:
            ev = self.store.get(dr.editing_id)
            if ev is not None:
                self.store.upsert(ev.with_changes(title=title, start=dr.start, end=dr.end,
                                                  all_day=dr.all_day, notes=dr.notes, dirty=True))
        else:
            cal = self.store.primary_calendar_id()
            self.store.upsert(Event(title=title, start=dr.start, end=dr.end, all_day=dr.all_day,
                                    notes=dr.notes, calendar_id=cal))
        self.ink.wipe()
        st.draft = None
        st.view = st.back_view
        st.cursor = dr.day
        self._say("Saved")
        self._request_sync()
        self.invalidate(Mode.FULL)

    def _request_sync(self) -> None:
        if self.sync is not None:
            self.sync.request()

    # ------------------------------------------------------------------ loop
    def tick(self) -> None:
        now = self.clock()
        st = self.state
        if self._recog_thread is not None and not self._recog_thread.is_alive():
            self._finish_recognition()
        # Auto-convert after the pen has been lifted for a while.
        a = self.settings.auto_convert_seconds
        if (a > 0 and st.view == View.DAY and not st.busy and not self.ink.empty
                and not self.ink.writing and not self._inking and self.ink.last_pen_up is not None
                and now - self.ink.last_pen_up >= a and self._last_pen is None):
            self.convert()
        if st.message and now >= self._message_until:
            st.message = ""
            self.invalidate(Mode.FAST)
        if self.sync is not None:
            v = self.sync.version
            if v != self._last_sync_version:
                self._last_sync_version = v
                self.invalidate()
        if st.today != self._today():
            self.invalidate(Mode.FULL)
        if self._needs_render:
            self.render()

    def run(self, poll_inputs: list[Callable[[], list[InputEvent]]], fps: float = 120) -> None:
        self.render(Mode.FULL)
        frame = 1.0 / fps
        while self.running:
            for poll in poll_inputs:
                for ev in poll():
                    self.handle(ev)
            self.tick()
            time.sleep(frame)
