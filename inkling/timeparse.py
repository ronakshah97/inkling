"""Turn recognized text like "Dentist 3pm" into an event.

The day comes from the page the person wrote on, unless the first line names a
span of days ("Vacation Dec 20-27", "Trip until Friday", "Camp for 5 days"),
which makes a multi-day event. The time (or time range) is found in the first
line and removed from the title; further lines become notes. A single time with
no end ("Call mom 3pm") makes an event with no length unless a default length
is given.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo

DEFAULT_DURATION = timedelta(0)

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
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_MON = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
_ORD = r"(?:3[01]|[12]\d|0?[1-9])"
_SUF = r"(?:st|nd|rd|th)"
_TO = r"\s*(?:-|–|—|to|through|thru|till|until)\s*"
_WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_WD = r"(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?\b\.?"
NOT_TIME = r"(?!\s*(?:[ap]\.?m\b|:\d|[ap]\b))"
# "Dec 20-27", "Dec 20 - Jan 2", "December 20th to 27th"
SPAN_MONTH_RE = re.compile(rf"\b(?P<m1>{_MON})\s*(?P<d1>{_ORD}){_SUF}?{_TO}(?:(?P<m2>{_MON})\s*)?(?P<d2>{_ORD}){_SUF}?\b{NOT_TIME}",
                           re.IGNORECASE)
# "20th-27th", "the 20th to the 27th"
SPAN_ORD_RE = re.compile(rf"\b(?:the\s+)?(?P<d1>{_ORD}){_SUF}{_TO}(?:the\s+)?(?P<d2>{_ORD}){_SUF}?\b", re.IGNORECASE)
# "until Friday", "through Dec 27", "till the 27th"
SPAN_UNTIL_RE = re.compile(rf"\b(?:until|till|thru|through)\s+(?:(?P<wd>{_WD})|(?P<m2>{_MON})\s*(?P<d2>{_ORD}){_SUF}?\b{NOT_TIME}|the\s+(?P<d3>{_ORD}){_SUF}?\b)",
                           re.IGNORECASE)
# "Dec 20" on its own moves the event to that day
DATE_RE = re.compile(rf"\b(?:on\s+)?(?P<m1>{_MON})\s*(?P<d1>{_ORD}){_SUF}?\b{NOT_TIME}", re.IGNORECASE)
# "for 5 days", "3 days", "for a week", "2 weeks"
SPAN_LEN_RE = re.compile(r"\b(?:for\s+)?(?P<n>\d{1,2}|a|one|two|three)\s+(?P<unit>days?|weeks?)\b", re.IGNORECASE)
_NUM_WORDS = {"a": 1, "one": 1, "two": 2, "three": 3}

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


def _month_num(name: str) -> int:
    return _MONTHS.index(name.lower().rstrip(".")[:3]) + 1


def _date_near(day: date, month: int, dom: int) -> date | None:
    """The date with this month and day closest after ``day`` (this year or next)."""
    for year in (day.year, day.year + 1):
        try:
            d = date(year, month, dom)
        except ValueError:
            return None
        if d >= day - timedelta(days=31):
            return d
    return None


def _dom_after(day: date, dom: int) -> date | None:
    """The next date on or after ``day`` with this day of the month."""
    y, m = day.year, day.month
    for _ in range(13):
        try:
            d = date(y, m, dom)
            if d >= day:
                return d
        except ValueError:
            pass
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return None


def find_span(text: str, day: date) -> tuple[date, date, str] | None:
    """Find a span of days (or one date) in ``text``: (first day, last day, matched text)."""
    m = SPAN_MONTH_RE.search(text)
    if m:
        m1 = _month_num(m.group("m1"))
        first = _date_near(day, m1, int(m.group("d1")))
        if first is None:
            return None
        m2 = _month_num(m.group("m2")) if m.group("m2") else m1
        last = _date_near(first, m2, int(m.group("d2")))
        if last is not None and last > first:
            return first, last, m.group(0)
    m = SPAN_ORD_RE.search(text)
    if m:
        first = _dom_after(day, int(m.group("d1")))
        last = _dom_after(first, int(m.group("d2"))) if first else None
        if first and last and last > first:
            return first, last, m.group(0)
    m = SPAN_UNTIL_RE.search(text)
    if m:
        last = None
        if m.group("wd"):
            wd = _WEEKDAYS.index(m.group("wd").lower()[:3])
            last = day + timedelta(days=(wd - day.weekday()) % 7 or 7)
        elif m.group("m2"):
            last = _date_near(day, _month_num(m.group("m2")), int(m.group("d2")))
        elif m.group("d3"):
            last = _dom_after(day, int(m.group("d3")))
        if last and last > day:
            return day, last, m.group(0)
    m = SPAN_LEN_RE.search(text)
    if m:
        n = _NUM_WORDS.get(m.group("n").lower()) or int(m.group("n"))
        days = n * (7 if m.group("unit").lower().startswith("week") else 1)
        if days >= 2:
            return day, day + timedelta(days=days - 1), m.group(0)
    m = DATE_RE.search(text)
    if m:
        d = _date_near(day, _month_num(m.group("m1")), int(m.group("d1")))
        if d is not None:
            return d, d, m.group(0)
    return None


def parse_event_text(text: str, day: date, tz: tzinfo,
                     default_duration: timedelta = DEFAULT_DURATION) -> ParsedEvent:
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    first = lines[0] if lines else ""
    notes = "\n".join(lines[1:])
    work = first
    for word, repl in WORDS.items():
        work = re.sub(rf"\b{word}\b", repl, work, flags=re.IGNORECASE)

    span = find_span(work, day)
    last_day = day
    span_text = ""
    if span:
        day, last_day, span_text = span
        work = work.replace(span_text, " ", 1)

    midnight = datetime(day.year, day.month, day.day, tzinfo=tz)
    extra = timedelta(days=(last_day - day).days)

    def joined(t: str) -> str:
        return " ".join(x for x in (span_text.strip(), t) if x)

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
        return ParsedEvent(title or first, start, end + extra, False, notes, joined(m.group(0).strip()))

    m = SINGLE_RE.search(work)
    if m and (m.group("aap") or m.group("am") or m.group("lead")):
        h = _to_24h(int(m.group("ah")), m.group("aap"), True)
        start = midnight + timedelta(hours=h, minutes=int(m.group("am") or 0))
        title = _clean_title(work[: m.start()] + " " + work[m.end():])
        return ParsedEvent(title or first, start, start + default_duration + extra, False, notes,
                           joined(m.group(0).strip()))

    title = _clean_title(ALLDAY_RE.sub("", work)) or first
    time_text = "all day" if ALLDAY_RE.search(first) else ""
    return ParsedEvent(title, midnight, midnight + extra + timedelta(days=1), True, notes,
                       joined(time_text))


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
    """"3:00 PM – 4:00 PM"; just "3:00 PM" for an event with no length."""
    if end <= start:
        return format_time(start)
    if end.date() != start.date():
        return f"{format_date(start.date())}, {format_time(start)} – {format_date(end.date())}, {format_time(end)}"
    return f"{format_time(start)} – {format_time(end)}"


def format_date(d: date) -> str:
    return f"{d.strftime('%b')} {d.day}"


def format_days(first: date, last: date) -> str:
    """"Dec 20 – 27", "Dec 30 – Jan 2"."""
    if first == last:
        return format_date(first)
    if first.month == last.month and first.year == last.year:
        return f"{format_date(first)} – {last.day}"
    return f"{format_date(first)} – {format_date(last)}"
