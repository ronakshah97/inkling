import pytest

from inkling.recognize.tidy import tidy_line


@pytest.mark.parametrize("raw, text, suspicious", [
    ("Dentist 3pm .", "Dentist 3pm", False),
    ("Call mom .", "Call mom", False),
    ("Team meeting 9-10", "Team meeting 9-10", False),
    ("Lunch with Sam", "Lunch with Sam", False),        # "Sam" is not a time
    ("Room 204 meeting", "Room 204 meeting", False),
    ("Dinner at 7", "Dinner at 7", False),
    ("Haircut 2 pm", "Haircut 2pm", False),
    ("Lunch with Sam 12-lpm .", "Lunch with Sam 12-1pm", True),
    ("Flight to Denver bam", "Flight to Denver 6am", True),
    ("Yoga 1o:3oam", "Yoga 10:30am", True),
    ("Dr Appointment ( 10am .", "Dr Appointment 10am", True),
    ("Soccer practice 51:30", "Soccer practice 51:30", True),
    ("Soccer practice 5 : 3.0", "Soccer practice 5:3.0", True),
])
def test_tidy_line(raw, text, suspicious):
    assert tidy_line(raw) == (text, suspicious)
