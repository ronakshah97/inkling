from datetime import date, datetime, timedelta, timezone

import pytest

pytest.importorskip("googleapiclient")
pytest.importorskip("httplib2")

from inkling.model import Event
from inkling.store import EventStore
from inkling.sync.google import GoogleSync, event_to_google, google_to_event
from inkling.sync.google_auth import NotSignedIn

from .conftest import TZ
from .fake_google import FakeGoogle, FakeService

NOW = datetime(2026, 12, 11, 16, 0, tzinfo=timezone.utc)


def setup():
    g = FakeGoogle()
    store = EventStore()
    sync = GoogleSync(store, lambda: FakeService(g), TZ, now=lambda: NOW)
    return g, store, sync


def titles(store, d):
    return [e.title for e in store.on_day(d, TZ)]


def test_first_sync_pulls_calendars_and_events_with_paging():
    g, store, sync = setup()
    g.add("me@example.com", "Dentist", "2026-12-17T15:00:00-07:00", "2026-12-17T16:00:00-07:00")
    g.add("me@example.com", "Lunch", "2026-12-17T12:00:00-07:00", "2026-12-17T13:00:00-07:00")
    g.add("me@example.com", "Gym", "2026-12-18T18:00:00-07:00", "2026-12-18T19:00:00-07:00")
    g.add("holidays", "Christmas", "2026-12-25", "2026-12-26", all_day=True)
    assert sync.sync_once()
    assert {c.id for c in store.calendars()} == {"me@example.com", "holidays"}
    assert store.primary_calendar_id() == "me@example.com"
    assert titles(store, date(2026, 12, 17)) == ["Lunch", "Dentist"]
    xmas = store.on_day(date(2026, 12, 25), TZ)[0]
    assert xmas.all_day and xmas.read_only and not xmas.dirty
    assert store.on_day(date(2026, 12, 26), TZ) == []
    assert sync.status_text(TZ) == "Synced 9:00 AM"


def test_incremental_sync_picks_up_changes_and_deletions():
    g, store, sync = setup()
    a = g.add("me@example.com", "A", "2026-12-17T09:00:00-07:00", "2026-12-17T10:00:00-07:00")
    sync.sync_once()
    g.calls.clear()
    g.add("me@example.com", "B", "2026-12-17T11:00:00-07:00", "2026-12-17T12:00:00-07:00")
    g.cancel("me@example.com", a["id"])
    sync.sync_once()
    assert "events.list:me@example.com:inc" in g.calls
    assert titles(store, date(2026, 12, 17)) == ["B"]


def test_local_create_is_pushed_once_and_not_duplicated():
    g, store, sync = setup()
    sync.sync_once()
    s = datetime(2026, 12, 17, 15, tzinfo=TZ)
    ev = store.upsert(Event("Dentist", s, s + timedelta(hours=1), notes="bring card",
                            calendar_id=store.primary_calendar_id()))
    sync.sync_once()
    saved = store.get(ev.id)
    assert saved.google_id and not saved.dirty
    gi = g.events["me@example.com"][saved.google_id]
    assert gi["summary"] == "Dentist" and gi["description"] == "bring card"
    assert gi["extendedProperties"]["private"]["inklingId"] == ev.id
    sync.sync_once()  # pulls its own insert back
    assert len(store.all()) == 1


def test_local_edit_and_delete_are_pushed():
    g, store, sync = setup()
    item = g.add("me@example.com", "Lunch", "2026-12-17T12:00:00-07:00", "2026-12-17T13:00:00-07:00")
    sync.sync_once()
    ev = store.by_google_id("me@example.com", item["id"])
    store.upsert(ev.with_changes(title="Lunch with Sam", dirty=True))
    sync.sync_once()
    assert g.events["me@example.com"][item["id"]]["summary"] == "Lunch with Sam"
    store.delete(ev.id)
    sync.sync_once()
    assert g.events["me@example.com"][item["id"]]["status"] == "cancelled"
    assert store.all() == []


def test_unpushed_local_edit_wins_over_remote_change():
    g, store, sync = setup()
    item = g.add("me@example.com", "Lunch", "2026-12-17T12:00:00-07:00", "2026-12-17T13:00:00-07:00")
    sync.sync_once()
    ev = store.by_google_id("me@example.com", item["id"])
    store.upsert(ev.with_changes(title="Mine", dirty=True))
    g.events["me@example.com"][item["id"]]["summary"] = "Theirs"
    g._touch("me@example.com", item["id"])
    # Pull before push would clobber; we push first, then pull.
    sync.sync_once()
    assert store.get(ev.id).title == "Mine"
    assert g.events["me@example.com"][item["id"]]["summary"] == "Mine"


def test_edit_of_event_deleted_remotely_is_dropped():
    g, store, sync = setup()
    item = g.add("me@example.com", "Lunch", "2026-12-17T12:00:00-07:00", "2026-12-17T13:00:00-07:00")
    sync.sync_once()
    ev = store.by_google_id("me@example.com", item["id"])
    del g.events["me@example.com"][item["id"]]
    store.upsert(ev.with_changes(title="x", dirty=True))
    assert sync.sync_once()
    assert store.get(ev.id) is None


def test_expired_sync_token_triggers_full_resync():
    g, store, sync = setup()
    g.add("me@example.com", "A", "2026-12-17T09:00:00-07:00", "2026-12-17T10:00:00-07:00")
    sync.sync_once()
    g.expired_tokens.add(store.sync_token("me@example.com"))
    g.add("me@example.com", "B", "2026-12-17T11:00:00-07:00", "2026-12-17T12:00:00-07:00")
    assert sync.sync_once()
    assert titles(store, date(2026, 12, 17)) == ["A", "B"]


def test_network_error_keeps_data_and_reports_offline():
    g, store, sync = setup()
    g.add("me@example.com", "A", "2026-12-17T09:00:00-07:00", "2026-12-17T10:00:00-07:00")
    sync.sync_once()
    s = datetime(2026, 12, 18, 9, tzinfo=TZ)
    ev = store.upsert(Event("Offline note", s, s + timedelta(hours=1), calendar_id="me@example.com"))
    g.fail_next = 503
    v = sync.version
    assert not sync.sync_once()
    assert sync.version == v + 1
    assert sync.status_text(TZ).startswith("Offline")
    assert store.get(ev.id).dirty  # still queued
    assert sync.sync_once()
    assert not store.get(ev.id).dirty


def test_not_signed_in():
    store = EventStore()

    def factory():
        raise NotSignedIn("Not signed in to Google yet")

    sync = GoogleSync(store, factory, TZ)
    assert not sync.sync_once()
    assert sync.status_text(TZ) == "Not signed in to Google"


def test_conversion_round_trip():
    s = datetime(2026, 12, 17, 15, tzinfo=TZ)
    ev = Event("Dentist", s, s + timedelta(hours=1), notes="n")
    body = event_to_google(ev, "America/Denver")
    assert body["start"] == {"dateTime": s.isoformat(), "timeZone": "America/Denver"}
    body.update(id="g1", updated="2026-12-11T10:00:00.000Z")
    back = google_to_event(body, "me", TZ, False)
    assert back.id == ev.id and back.start == s and back.notes == "n" and back.google_id == "g1"
    allday = Event("Trip", datetime(2026, 12, 17, tzinfo=TZ), datetime(2026, 12, 19, tzinfo=TZ), all_day=True)
    b = event_to_google(allday, None)
    assert b["start"] == {"date": "2026-12-17"} and b["end"] == {"date": "2026-12-19"}
    back = google_to_event(dict(b, id="g2"), "me", TZ, False)
    assert back.all_day and (back.end - back.start).days == 2
    # A time with no length goes to Google with end == start, and comes back that way.
    point = Event("Call mom", s, s)
    b = event_to_google(point, None)
    assert b["start"]["dateTime"] == b["end"]["dateTime"]
    assert google_to_event(dict(b, id="g3"), "me", TZ, False).end == s


def test_background_thread_runs_on_request():
    import time

    from inkling.sync.google import wait_until

    g, store, sync = setup()
    sync.interval_s = 3600
    sync.start()
    try:
        assert wait_until(lambda: sync.last_ok is not None, 3)
        g.add("me@example.com", "New", "2026-12-17T09:00:00-07:00", "2026-12-17T10:00:00-07:00")
        sync.request()
        assert wait_until(lambda: titles(store, date(2026, 12, 17)) == ["New"], 3)
    finally:
        sync.stop()
        time.sleep(0.05)
