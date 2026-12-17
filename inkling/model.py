"""Core data types."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta


def new_id() -> str:
    return uuid.uuid4().hex


@dataclass(frozen=True)
class Event:
    """One calendar event, as Inkling stores it.

    Times are timezone-aware datetimes. All-day events use midnight-to-midnight
    in the local timezone and ``all_day=True``.
    """

    title: str
    start: datetime
    end: datetime
    all_day: bool = False
    notes: str = ""
    calendar_id: str = "primary"
    id: str = field(default_factory=new_id)
    google_id: str | None = None
    etag: str | None = None
    updated: datetime | None = None
    # Local edits not yet pushed to Google.
    dirty: bool = True
    deleted: bool = False
    # Read-only calendars (e.g. holidays) can't be edited on the device.
    read_only: bool = False

    def with_changes(self, **kw) -> "Event":
        return replace(self, **kw)

    def occurs_on(self, day: date) -> bool:
        tz = self.start.tzinfo
        day_start = datetime(day.year, day.month, day.day, tzinfo=tz)
        day_end = day_start + timedelta(days=1)
        return self.start < day_end and self.end > day_start

    @property
    def duration(self) -> timedelta:
        return self.end - self.start


@dataclass(frozen=True)
class Calendar:
    id: str
    name: str
    primary: bool = False
    read_only: bool = False
    visible: bool = True
