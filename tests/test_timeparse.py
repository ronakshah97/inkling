from datetime import date, timedelta, timezone

import pytest

from inkling.timeparse import format_short_time, format_time, parse_event_text

TZ = timezone(timedelta(hours=-7))
DAY = date(2026, 12, 17)


def hm(dt):
    return (dt.hour, dt.minute)


@pytest.mark.parametrize(
    "text,title,start,end",
    [
        ("Dentist 3pm", "Dentist", (15, 0), (16, 0)),
        ("Dentist at 3:30 pm", "Dentist", (15, 30), (16, 30)),
        ("3pm Dentist", "Dentist", (15, 0), (16, 0)),
        ("Lunch with Sam 12-1pm", "Lunch with Sam", (12, 0), (13, 0)),
        ("Standup 9:30am", "Standup", (9, 30), (10, 30)),
        ("Meeting 10am-11:30am", "Meeting", (10, 0), (11, 30)),
        ("Meeting 10 to 11:30", "Meeting", (10, 0), (11, 30)),
        ("Dinner at 7", "Dinner", (19, 0), (20, 0)),
        ("Gym @ 6", "Gym", (18, 0), (19, 0)),
        ("Call 15:00", "Call", (15, 0), (16, 0)),
        ("Lunch noon", "Lunch", (12, 0), (13, 0)),
        ("Workshop 11am-1pm", "Workshop", (11, 0), (13, 0)),
        ("Party 9pm-1am", "Party", (21, 0), (1, 0)),
        ("Shift 3-11pm", "Shift", (15, 0), (23, 0)),
        ("Flight 218 9:40am", "Flight 218", (9, 40), (10, 40)),
    ],
)
def test_times(text, title, start, end):
    p = parse_event_text(text, DAY, TZ)
    assert p.title == title
    assert not p.all_day
    assert hm(p.start) == start
    assert hm(p.end) == end
    assert p.start.date() == DAY
    assert p.end > p.start


def test_overnight_range_ends_next_day():
    p = parse_event_text("Party 9pm-1am", DAY, TZ)
    assert p.end.date() == DAY + timedelta(days=1)


def test_no_time_is_all_day():
    p = parse_event_text("Mia's birthday", DAY, TZ)
    assert p.all_day and p.title == "Mia's birthday"
    assert p.end - p.start == timedelta(days=1)


def test_explicit_all_day():
    p = parse_event_text("Hike all day", DAY, TZ)
    assert p.all_day and p.title == "Hike"


def test_numbers_without_time_markers_stay_in_title():
    p = parse_event_text("Room 204 cleanup", DAY, TZ)
    assert p.all_day and p.title == "Room 204 cleanup"


def test_second_line_is_notes():
    p = parse_event_text("Dentist 3pm\nbring insurance card", DAY, TZ)
    assert p.title == "Dentist" and p.notes == "bring insurance card"


def test_formatting():
    p = parse_event_text("x 3:05pm", DAY, TZ)
    assert format_time(p.start) == "3:05 PM"
    assert format_short_time(p.start) == "3:05p"
    q = parse_event_text("x 12am", DAY, TZ)
    assert format_time(q.start) == "12:00 AM"
