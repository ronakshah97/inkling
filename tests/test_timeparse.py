from datetime import date, timedelta, timezone

import pytest

from inkling.timeparse import (format_days, format_range, format_short_time, format_time,
                                parse_event_text)

TZ = timezone(timedelta(hours=-7))
DAY = date(2026, 12, 17)


def hm(dt):
    return (dt.hour, dt.minute)


@pytest.mark.parametrize(
    "text,title,start,end",
    [
        ("Dentist 3pm", "Dentist", (15, 0), (15, 0)),
        ("Dentist at 3:30 pm", "Dentist", (15, 30), (15, 30)),
        ("3pm Dentist", "Dentist", (15, 0), (15, 0)),
        ("Lunch with Sam 12-1pm", "Lunch with Sam", (12, 0), (13, 0)),
        ("Standup 9:30am", "Standup", (9, 30), (9, 30)),
        ("Meeting 10am-11:30am", "Meeting", (10, 0), (11, 30)),
        ("Meeting 10 to 11:30", "Meeting", (10, 0), (11, 30)),
        ("Dinner at 7", "Dinner", (19, 0), (19, 0)),
        ("Gym @ 6", "Gym", (18, 0), (18, 0)),
        ("Call 15:00", "Call", (15, 0), (15, 0)),
        ("Lunch noon", "Lunch", (12, 0), (12, 0)),
        ("Workshop 11am-1pm", "Workshop", (11, 0), (13, 0)),
        ("Party 9pm-1am", "Party", (21, 0), (1, 0)),
        ("Shift 3-11pm", "Shift", (15, 0), (23, 0)),
        ("Flight 218 9:40am", "Flight 218", (9, 40), (9, 40)),
    ],
)
def test_times(text, title, start, end):
    p = parse_event_text(text, DAY, TZ)
    assert p.title == title
    assert not p.all_day
    assert hm(p.start) == start
    assert hm(p.end) == end
    assert p.start.date() == DAY
    assert p.end >= p.start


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


def test_default_length_can_be_set():
    p = parse_event_text("Dentist 3pm", DAY, TZ, timedelta(hours=1))
    assert hm(p.end) == (16, 0)


@pytest.mark.parametrize("text,title,first,last", [
    ("Vacation Dec 20-27", "Vacation", date(2026, 12, 20), date(2026, 12, 27)),
    ("Ski trip Dec 30 - Jan 2", "Ski trip", date(2026, 12, 30), date(2027, 1, 2)),
    ("December 20th to 27th Vacation", "Vacation", date(2026, 12, 20), date(2026, 12, 27)),
    ("Visit 20th-27th", "Visit", date(2026, 12, 20), date(2026, 12, 27)),
    ("Vacation until Friday", "Vacation", DAY, date(2026, 12, 18)),   # DAY is a Thursday
    ("Mom here through Thursday", "Mom here", DAY, date(2026, 12, 24)),
    ("Trip till the 3rd", "Trip", DAY, date(2027, 1, 3)),
    ("Camp for 5 days", "Camp", DAY, date(2026, 12, 21)),
    ("Mom visits for a week", "Mom visits", DAY, date(2026, 12, 23)),
    ("Spring break Mar 1-5", "Spring break", date(2027, 3, 1), date(2027, 3, 5)),
])
def test_multi_day(text, title, first, last):
    p = parse_event_text(text, DAY, TZ)
    assert (p.title, p.all_day) == (title, True)
    assert p.start.date() == first
    assert p.end.date() == last + timedelta(days=1)  # end is exclusive, like Google


def test_multi_day_with_times():
    p = parse_event_text("Conference Dec 20-22 9am-5pm", DAY, TZ)
    assert p.title == "Conference" and not p.all_day
    assert (p.start.day, hm(p.start), p.end.day, hm(p.end)) == (20, (9, 0), 22, (17, 0))


def test_single_written_date_moves_the_event():
    p = parse_event_text("Dinner Dec 20 at 7", DAY, TZ)
    assert (p.title, p.start.date(), hm(p.start)) == ("Dinner", date(2026, 12, 20), (19, 0))


@pytest.mark.parametrize("text", ["Lunch with May at 12", "Meet Sam 5pm", "Room 20-27"])
def test_things_that_are_not_dates(text):
    p = parse_event_text(text, DAY, TZ)
    assert p.start.date() == DAY and p.end - p.start <= timedelta(days=1)


def test_range_and_day_formatting():
    s = parse_event_text("Call mom 3pm", DAY, TZ)
    assert format_range(s.start, s.end) == "3:00 PM"
    assert format_days(date(2026, 12, 20), date(2026, 12, 27)) == "Dec 20 – 27"
    assert format_days(date(2026, 12, 30), date(2027, 1, 2)) == "Dec 30 – Jan 2"
