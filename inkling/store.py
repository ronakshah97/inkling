"""SQLite storage for events, calendars and sync state.

Only text is stored: handwriting is never persisted.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import date, datetime, timedelta, tzinfo
from pathlib import Path

from .model import Calendar, Event

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    all_day INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    calendar_id TEXT NOT NULL,
    google_id TEXT,
    etag TEXT,
    updated TEXT,
    dirty INTEGER NOT NULL DEFAULT 1,
    deleted INTEGER NOT NULL DEFAULT 0,
    read_only INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS events_start ON events(start);
CREATE UNIQUE INDEX IF NOT EXISTS events_google ON events(calendar_id, google_id)
    WHERE google_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS calendars (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    is_primary INTEGER NOT NULL DEFAULT 0,
    read_only INTEGER NOT NULL DEFAULT 0,
    visible INTEGER NOT NULL DEFAULT 1,
    sync_token TEXT
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def _dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


class EventStore:
    def __init__(self, path: str | Path = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.executescript(SCHEMA)
            self._db.commit()

    # ---- events -------------------------------------------------------
    def _row_to_event(self, r: sqlite3.Row) -> Event:
        return Event(
            id=r["id"],
            title=r["title"],
            start=datetime.fromisoformat(r["start"]),
            end=datetime.fromisoformat(r["end"]),
            all_day=bool(r["all_day"]),
            notes=r["notes"],
            calendar_id=r["calendar_id"],
            google_id=r["google_id"],
            etag=r["etag"],
            updated=_dt(r["updated"]),
            dirty=bool(r["dirty"]),
            deleted=bool(r["deleted"]),
            read_only=bool(r["read_only"]),
        )

    def upsert(self, ev: Event) -> Event:
        with self._lock:
            self._db.execute(
                """INSERT INTO events (id,title,start,end,all_day,notes,calendar_id,
                       google_id,etag,updated,dirty,deleted,read_only)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET title=excluded.title,
                       start=excluded.start, end=excluded.end,
                       all_day=excluded.all_day, notes=excluded.notes,
                       calendar_id=excluded.calendar_id, google_id=excluded.google_id,
                       etag=excluded.etag, updated=excluded.updated,
                       dirty=excluded.dirty, deleted=excluded.deleted,
                       read_only=excluded.read_only""",
                (
                    ev.id, ev.title, ev.start.isoformat(), ev.end.isoformat(),
                    int(ev.all_day), ev.notes, ev.calendar_id, ev.google_id, ev.etag,
                    ev.updated.isoformat() if ev.updated else None,
                    int(ev.dirty), int(ev.deleted), int(ev.read_only),
                ),
            )
            self._db.commit()
        return ev

    def get(self, event_id: str) -> Event | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
        return self._row_to_event(r) if r else None

    def by_google_id(self, calendar_id: str, google_id: str) -> Event | None:
        with self._lock:
            r = self._db.execute(
                "SELECT * FROM events WHERE calendar_id=? AND google_id=?",
                (calendar_id, google_id),
            ).fetchone()
        return self._row_to_event(r) if r else None

    def delete(self, event_id: str) -> None:
        """Mark deleted; the row is purged after the deletion syncs."""
        ev = self.get(event_id)
        if ev is None:
            return
        if ev.google_id is None:
            self.purge(event_id)
        else:
            self.upsert(ev.with_changes(deleted=True, dirty=True))

    def purge(self, event_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM events WHERE id=?", (event_id,))
            self._db.commit()

    def between(self, start: datetime, end: datetime, visible_only: bool = True) -> list[Event]:
        """Events overlapping [start, end), sorted all-day first then by start.

        Comparison is done on parsed datetimes, so mixed UTC offsets work.
        """
        # Coarse SQL prefilter with a 2-day margin for offset differences.
        lo = (start - timedelta(days=2)).isoformat()
        hi = (end + timedelta(days=2)).isoformat()
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM events WHERE deleted=0 AND start < ? AND end > ?",
                (hi, lo),
            ).fetchall()
            hidden = set()
            if visible_only:
                hidden = {
                    r["id"] for r in self._db.execute("SELECT id FROM calendars WHERE visible=0")
                }
        evs = [self._row_to_event(r) for r in rows]
        # An event with no length (end == start) counts at its start time.
        evs = [e for e in evs if e.start < end and (e.end > start or e.start >= start)
               and e.calendar_id not in hidden]
        evs.sort(key=lambda e: (not e.all_day, e.start, e.title.lower()))
        return evs

    def on_day(self, day: date, tz: tzinfo) -> list[Event]:
        s = datetime(day.year, day.month, day.day, tzinfo=tz)
        return self.between(s, s + timedelta(days=1))

    def dirty(self) -> list[Event]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM events WHERE dirty=1").fetchall()
        return [self._row_to_event(r) for r in rows]

    def all(self) -> list[Event]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM events").fetchall()
        return [self._row_to_event(r) for r in rows]

    # ---- calendars ----------------------------------------------------
    def upsert_calendar(self, cal: Calendar) -> None:
        with self._lock:
            self._db.execute(
                """INSERT INTO calendars (id,name,is_primary,read_only,visible)
                   VALUES (?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET name=excluded.name,
                       is_primary=excluded.is_primary, read_only=excluded.read_only""",
                (cal.id, cal.name, int(cal.primary), int(cal.read_only), int(cal.visible)),
            )
            self._db.commit()

    def calendars(self) -> list[Calendar]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM calendars ORDER BY is_primary DESC, name").fetchall()
        return [
            Calendar(r["id"], r["name"], bool(r["is_primary"]), bool(r["read_only"]), bool(r["visible"]))
            for r in rows
        ]

    def primary_calendar_id(self) -> str:
        for c in self.calendars():
            if c.primary:
                return c.id
        return "primary"

    def set_visible(self, calendar_id: str, visible: bool) -> None:
        with self._lock:
            self._db.execute("UPDATE calendars SET visible=? WHERE id=?", (int(visible), calendar_id))
            self._db.commit()

    def sync_token(self, calendar_id: str) -> str | None:
        with self._lock:
            r = self._db.execute("SELECT sync_token FROM calendars WHERE id=?", (calendar_id,)).fetchone()
        return r["sync_token"] if r else None

    def set_sync_token(self, calendar_id: str, token: str | None) -> None:
        with self._lock:
            self._db.execute("UPDATE calendars SET sync_token=? WHERE id=?", (token, calendar_id))
            self._db.commit()

    def remove_calendar_events(self, calendar_id: str) -> None:
        """Drop every synced event of a calendar (used for a full resync)."""
        with self._lock:
            self._db.execute(
                "DELETE FROM events WHERE calendar_id=? AND google_id IS NOT NULL AND dirty=0",
                (calendar_id,),
            )
            self._db.commit()

    # ---- meta -----------------------------------------------------------
    def get_meta(self, key: str) -> str | None:
        with self._lock:
            r = self._db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else None

    def set_meta(self, key: str, value: str) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            self._db.commit()

    def close(self) -> None:
        self._db.close()
