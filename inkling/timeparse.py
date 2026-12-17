"""Turn recognized text like "Dentist 3pm" into an event.

The day always comes from the page the person wrote on; this module only
finds the time (or time range) in the first line, removes it from the title,
and treats any further lines as notes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo

DEFAULT_DURATION = timedelta(hours=1)

_AMPM = r"(?:\s*(?P<{p}>a\.?m\.?|p\.?m\.?|a|p)\b)?"
_CLOCK = r"(?P<{h}>[01]?\d|2[0-3])(?:[:.](?P<{m}>[0-5]\d))?"


def _clock(prefix: str) -> str:
    return _CLOCK.format(h=prefix + "h", m=prefix + "m") + _AMPM.format(p=prefix + "ap")


# "3-4pm", "3pm - 4:30pm", "10am to noon" handled via normalisation of words first.
RANGE_RE = re.compile(
    r"(?<![\w:])(?:from\s+)?" + _clock("a") + r"\s*(?:-|–|—|to|till|until)\s*" + _clock("b") + r"(?![\w:])",
    re.IGNORECASE,
)
SINGLE_RE = re.compile(r"(?<![\w:])(?:(?P<lead>at|@)\s*)?" + _clock("a") + r"(?![\w:])", re.IGNORECASE)
ALLDAY_RE = re.compile(r"\ball[\s-]?day\b", re.IGNORECASE)
WORDS = {"noon": "12:00pm", "midday": "12:00pm", "midnight": "12:00am"}


@dataclass(frozen=True)
class ParsedEvent:
    title: str
    start: datetime
    end: datetime
    all_day: bool
    notes: str
    time_text: str  # the part of the text read as the time ("" if none)


def _to_24h(h: int, ap: str | None, assume_pm_for_small: bool) -> int:
    if ap:
        pm = ap.lower().startswith("p")
        if h == 12:
            return 12 if pm else 0
        return h + 12 if pm and h < 12 else h
    if h > 12:
        return h
    if assume_pm_for_small and 1 <= h <= 7:
        # "Dinner at 7" means 7pm: nobody writes a 1-7am event without am.
        return h + 12
    return h


def _clean_title(text: str) -> str:
    t = re.sub(r"\s+", " ", text).strip(" ,;:-–—@")
    t = re.sub(r"\b(?:at|from|@)\s*$", "", t, flags=re.IGNORECASE).strip(" ,;:-–—@")
    return t


def parse_event_text(text: str, day: date, tz: tzinfo,
                     default_duration: timedelta = DEFAULT_DURATION) -> ParsedEvent:
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    first = lines[0] if lines else ""
    notes = "\n".join(lines[1:])
    work = first
    for word, repl in WORDS.items():
        work = re.sub(rf"\b{word}\b", repl, work, flags=re.IGNORECASE)

    midnight = datetime(day.year, day.month, day.day, tzinfo=tz)

    m = RANGE_RE.search(work)
    if m and (m.group("aap") or m.group("bap") or m.group("am") or m.group("bm")
              or re.search(r"\b(to|till|until|from)\b", m.group(0), re.IGNORECASE)):
        a_h, b_h = int(m.group("ah")), int(m.group("bh"))
        a_ap = m.group("aap")
        b_ap = m.group("bap")
        # "3-4pm": the first time borrows the second's am/pm when it makes sense.
        if not a_ap and b_ap:
            cand = _to_24h(a_h, b_ap, False)
            end_h = _to_24h(b_h, b_ap, False)
            a_ap = b_ap if cand <= end_h else ("am" if b_ap.lower().startswith("p") else "pm")
        start_h = _to_24h(a_h, a_ap, True)
        end_h = _to_24h(b_h, b_ap, not b_ap and start_h >= 12)
        start = midnight + timedelta(hours=start_h, minutes=int(m.group("am") or 0))
        end = midnight + timedelta(hours=end_h, minutes=int(m.group("bm") or 0))
        if end <= start:
            end += timedelta(hours=12) if end + timedelta(hours=12) > start and not b_ap else timedelta(days=1)
        title = _clean_title(work[: m.start()] + " " + work[m.end():])
        return ParsedEvent(title or first, start, end, False, notes, m.group(0).strip())

    m = SINGLE_RE.search(work)
    if m and (m.group("aap") or m.group("am") or m.group("lead")):
        h = _to_24h(int(m.group("ah")), m.group("aap"), True)
        start = midnight + timedelta(hours=h, minutes=int(m.group("am") or 0))
        title = _clean_title(work[: m.start()] + " " + work[m.end():])
        return ParsedEvent(title or first, start, start + default_duration, False, notes, m.group(0).strip())

    title = _clean_title(ALLDAY_RE.sub("", first)) or first
    return ParsedEvent(title, midnight, midnight + timedelta(days=1), True, notes,
                       "all day" if ALLDAY_RE.search(first) else "")


def format_time(dt: datetime) -> str:
    h = dt.hour % 12 or 12
    suffix = "AM" if dt.hour < 12 else "PM"
    return f"{h}:{dt.minute:02d} {suffix}"


def format_short_time(dt: datetime) -> str:
    """Compact time for month cells: 9a, 12:30p."""
    h = dt.hour % 12 or 12
    suffix = "a" if dt.hour < 12 else "p"
    return f"{h}{suffix}" if dt.minute == 0 else f"{h}:{dt.minute:02d}{suffix}"


def format_range(start: datetime, end: datetime) -> str:
    return f"{format_time(start)} – {format_time(end)}"
