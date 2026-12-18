"""Sample data and screenshot rendering (``inkling screens``)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .ink import InkPage, Point
from .model import Calendar, Event
from .store import EventStore

SAMPLE = [
    (2, "6:00p", 60, "Yoga"),
    (4, None, 0, "Mia's birthday"),
    (7, "9:30a", 30, "Standup"), (7, "6:00p", 60, "Gym"),
    (8, "12:30p", 60, "Team lunch"),
    (9, "8:00a", 60, "Car service"),
    (10, "7:00p", 90, "Book club"),
    (11, "10:00a", 45, "Haircut"), (11, "5:30p", 0, "Pick up parcel"),
    (12, None, 0, "Hike"),
    (14, None, 3, "Grandma visiting"),
    (15, "9:00a", 120, "Quarterly review"),
    (17, "12:00p", 60, "Lunch with Sam"), (17, "6:30p", 60, "Piano lesson"),
    (19, "7:00p", 180, "Holiday party"),
    (22, "3:00p", 60, "Wrap gifts"),
    (24, "9:40a", 180, "Flight 218"), (24, "1:00p", 60, "Rental car"), (24, "7:00p", 60, "Dinner with family"),
    (25, None, 0, "Christmas"), (25, "4:00p", 180, "Family dinner"),
    (26, None, 5, "Ski trip"),
    (31, "9:00p", 240, "New Year party"),
]


def _t(s: str) -> tuple[int, int]:
    pm = s.endswith("p")
    h, m = s[:-1].split(":")
    h = int(h) % 12 + (12 if pm else 0)
    return h, int(m)


def seed(store: EventStore, tz, year: int = 2026, month: int = 12) -> None:
    store.upsert_calendar(Calendar("primary", "Personal", primary=True))
    # (day, start time or None for all day, minutes long (days for all day), title)
    for day, t, mins, title in SAMPLE:
        d = date(year, month, day)
        if t is None:
            s = datetime(d.year, d.month, d.day, tzinfo=tz)
            store.upsert(Event(title, s, s + timedelta(days=max(1, mins)), all_day=True, dirty=False))
        else:
            h, m = _t(t)
            s = datetime(d.year, d.month, d.day, h, m, tzinfo=tz)
            store.upsert(Event(title, s, s + timedelta(minutes=mins), dirty=False))


def scribble(page: InkPage, text_rows: list[tuple[float, float, float, int]], t0: float = 0.0) -> None:
    """Draw fake cursive-looking loops: (x, y, width, letters) per row."""
    import math

    t = t0
    for x, y, w, letters in text_rows:
        step = w / max(1, letters)
        for i in range(letters):
            cx = x + i * step
            page.pen_down(Point(cx, y, 0.6, t))
            for k in range(1, 13):
                a = k / 12 * 2 * math.pi
                t += 0.01
                page.pen_move(Point(cx + step * 0.45 * (1 - math.cos(a)) / 2 + step * k / 24,
                                    y - 26 * math.sin(a / 2) - (14 if i % 3 == 0 else 0) * math.sin(a), 0.6, t))
            page.pen_up(None)
            t += 0.05


def render_all(out: Path) -> list[Path]:
    """Render month, week, day (with writing) and review to PNGs."""
    from .app import App
    from .config import Settings
    from .display.png import PngDisplay
    from .recognize.base import LineResult, Recognition
    from .recognize.fake import ScriptedRecognizer
    from .ui.state import View

    out.mkdir(parents=True, exist_ok=True)
    tz = timezone(timedelta(hours=-7))
    settings = Settings(timezone="", auto_convert_seconds=1.5)
    settings.timezone = ""
    store = EventStore()
    seed(store, tz)
    rec = ScriptedRecognizer([Recognition((
        LineResult("Dentist 3pm", 0.9, ("Dentists 3pm",)),
        LineResult("bring insurance card", 0.6, (), {"insurance": ("insurance", "insurer")}),
    ), "demo"), Recognition((LineResult("Vacation Dec 20-23", 0.9),), "demo")])
    disp = PngDisplay(settings.width, settings.height)
    app = App(settings, store, disp, rec, today=lambda: date(2026, 12, 11), background=False)
    app.tz = tz
    paths = []

    def snap(name):
        if name != "6-month-after-save":
            app.state.message = ""  # only show the "Saved" notice where it belongs
        app.render()
        p = out / f"{name}.png"
        disp.save(p)
        paths.append(p)

    snap("1-month")
    app.do("view", View.WEEK)
    app.state.cursor = date(2026, 12, 15)  # a week with a multi-day event
    snap("2-week")
    app.state.cursor = date(2026, 12, 11)
    app.do("view", View.MONTH)
    app.do("open_day", date(2026, 12, 17))
    snap("3-day-empty")
    scribble(app.ink, [(640, 330, 520, 9), (660, 470, 700, 14)])
    snap("4-day-writing")
    app.do("convert")
    snap("5-review")
    app.do("save")
    snap("6-month-after-save")
    app.do("open_day", date(2026, 12, 17))
    scribble(app.ink, [(640, 330, 600, 12)])
    app.do("convert")
    snap("7-review-multi-day")
    app.do("save")
    app.do("view", View.WEEK)
    app.state.cursor = date(2026, 12, 22)
    snap("8-week-multi-day")
    return paths
