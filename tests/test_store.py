from datetime import date, datetime, timedelta, timezone

from inkling.model import Calendar, Event
from inkling.store import EventStore

from .conftest import TZ


def ev(title, day, h, mins=60, **kw):
    s = datetime(2026, 12, day, h, tzinfo=TZ)
    return Event(title, s, s + timedelta(minutes=mins), **kw)


def test_upsert_get_and_day_query(tmp_path):
    st = EventStore(tmp_path / "x.db")
    a = st.upsert(ev("A", 17, 15))
    st.upsert(ev("B", 17, 9))
    st.upsert(ev("C", 18, 9))
    day = st.on_day(date(2026, 12, 17), TZ)
    assert [e.title for e in day] == ["B", "A"]
    assert st.get(a.id).title == "A"
    # survives reopening
    st.close()
    st2 = EventStore(tmp_path / "x.db")
    assert len(st2.all()) == 3


def test_all_day_sorted_first_and_multi_day():
    st = EventStore()
    s = datetime(2026, 12, 17, tzinfo=TZ)
    st.upsert(Event("Trip", s, s + timedelta(days=3), all_day=True))
    st.upsert(ev("A", 17, 8))
    assert [e.title for e in st.on_day(date(2026, 12, 17), TZ)] == ["Trip", "A"]
    assert [e.title for e in st.on_day(date(2026, 12, 19), TZ)] == ["Trip"]
    assert st.on_day(date(2026, 12, 20), TZ) == []


def test_mixed_offsets_compare_correctly():
    st = EventStore()
    # 23:30 UTC on the 17th is 16:30 on the 17th in UTC-7
    s = datetime(2026, 12, 17, 23, 30, tzinfo=timezone.utc)
    st.upsert(Event("UTC event", s, s + timedelta(hours=1)))
    assert [e.title for e in st.on_day(date(2026, 12, 17), TZ)] == ["UTC event"]
    assert st.on_day(date(2026, 12, 18), TZ) == []


def test_delete_unsynced_purges_and_synced_marks():
    st = EventStore()
    a = st.upsert(ev("local", 17, 9))
    b = st.upsert(ev("synced", 17, 10, google_id="g1", dirty=False))
    st.delete(a.id)
    st.delete(b.id)
    assert st.get(a.id) is None
    gb = st.get(b.id)
    assert gb.deleted and gb.dirty
    assert st.on_day(date(2026, 12, 17), TZ) == []


def test_hidden_calendars_and_tokens():
    st = EventStore()
    st.upsert_calendar(Calendar("me", "Me", primary=True))
    st.upsert_calendar(Calendar("work", "Work"))
    st.upsert(ev("mine", 17, 9, calendar_id="me"))
    st.upsert(ev("work", 17, 10, calendar_id="work"))
    st.set_visible("work", False)
    assert [e.title for e in st.on_day(date(2026, 12, 17), TZ)] == ["mine"]
    assert st.primary_calendar_id() == "me"
    st.set_sync_token("me", "tok")
    assert st.sync_token("me") == "tok"
    st.set_meta("k", "v")
    assert st.get_meta("k") == "v"
