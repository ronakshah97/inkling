"""Two-way Google Calendar sync.

* Pull: incremental sync with Google's sync tokens, one per calendar; a 410
  ("token expired") triggers a fresh full sync of that calendar.
* Push: events created, changed or deleted on the device (``dirty`` rows).
* Conflicts: a local edit that hasn't been pushed yet wins; it's pushed on
  the same pass.
* Google's push notifications need a public web server, so the Pi polls
  instead (every few minutes, and right after you save something).

Recurring events are shown as their individual occurrences
(``singleEvents=True``); changing one occurrence changes only that one.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Callable

from ..model import Calendar, Event
from ..store import EventStore
from .google_auth import NotSignedIn

log = logging.getLogger(__name__)

PAST_WINDOW = timedelta(days=60)   # how far back the first sync reaches
READ_ONLY_ROLES = {"reader", "freeBusyReader"}
INKLING_KEY = "inklingId"


def _status(err) -> int | None:
    resp = getattr(err, "resp", None)
    try:
        return int(getattr(resp, "status", None))
    except (TypeError, ValueError):
        return None


def _http_error_types() -> tuple[type[BaseException], ...]:
    try:
        from googleapiclient.errors import HttpError

        return (HttpError,)
    except ImportError:  # pragma: no cover
        return ()


def google_to_event(item: dict, calendar_id: str, tz: tzinfo, read_only: bool) -> Event | None:
    s, e = item.get("start", {}), item.get("end", {})
    if "dateTime" in s:
        start = datetime.fromisoformat(s["dateTime"].replace("Z", "+00:00")).astimezone(tz)
        end = datetime.fromisoformat(e.get("dateTime", s["dateTime"]).replace("Z", "+00:00")).astimezone(tz)
        all_day = False
    elif "date" in s:
        sd = date.fromisoformat(s["date"])
        ed = date.fromisoformat(e.get("date", s["date"]))
        start = datetime(sd.year, sd.month, sd.day, tzinfo=tz)
        end = datetime(ed.year, ed.month, ed.day, tzinfo=tz)
        if end <= start:
            end = start + timedelta(days=1)
        all_day = True
    else:
        return None
    updated = item.get("updated")
    local_id = (item.get("extendedProperties", {}).get("private", {}) or {}).get(INKLING_KEY)
    kw = {}
    if local_id:
        kw["id"] = local_id
    return Event(
        title=item.get("summary", "(no title)"),
        start=start, end=end, all_day=all_day,
        notes=item.get("description", "") or "",
        calendar_id=calendar_id, google_id=item["id"], etag=item.get("etag"),
        updated=datetime.fromisoformat(updated.replace("Z", "+00:00")) if updated else None,
        dirty=False, deleted=False, read_only=read_only, **kw,
    )


def event_to_google(ev: Event, tz_name: str | None) -> dict:
    body: dict = {
        "summary": ev.title,
        "description": ev.notes or "",
        "extendedProperties": {"private": {INKLING_KEY: ev.id}},
    }
    if ev.all_day:
        body["start"] = {"date": ev.start.date().isoformat()}
        body["end"] = {"date": ev.end.date().isoformat()}
    else:
        body["start"] = {"dateTime": ev.start.isoformat()}
        body["end"] = {"dateTime": ev.end.isoformat()}
        if tz_name:
            body["start"]["timeZone"] = tz_name
            body["end"]["timeZone"] = tz_name
    return body


class GoogleSync:
    def __init__(self, store: EventStore, service_factory: Callable[[], object], tz: tzinfo,
                 interval_s: float = 300, now: Callable[[], datetime] | None = None):
        self.store = store
        self.service_factory = service_factory
        self.tz = tz
        self.tz_name = getattr(tz, "key", None)
        self.interval_s = interval_s
        self._now = now or (lambda: datetime.now(timezone.utc))
        self.version = 0
        self.last_ok: datetime | None = None
        self.last_error: str = ""
        self.signed_in = True
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    # ---- background loop --------------------------------------------------
    def start(self) -> "GoogleSync":
        self._thread = threading.Thread(target=self._loop, name="google-sync", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def request(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        backoff = 0.0
        while not self._stop.is_set():
            ok = self.sync_once()
            backoff = 0.0 if ok else min(900.0, max(30.0, backoff * 2))
            self._wake.wait(backoff or self.interval_s)
            self._wake.clear()

    # ---- status -------------------------------------------------------------
    def status_text(self, tz: tzinfo) -> str:
        if not self.signed_in:
            return "Not signed in to Google"
        if self.last_ok is None:
            return "Offline" if self.last_error else "Syncing…"
        t = self.last_ok.astimezone(tz)
        h = t.hour % 12 or 12
        stamp = f"{h}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"
        return f"Offline · synced {stamp}" if self.last_error else f"Synced {stamp}"

    # ---- one pass -----------------------------------------------------------
    def sync_once(self) -> bool:
        with self._lock:
            try:
                svc = self.service_factory()
                self.signed_in = True
                self._sync_calendars(svc)
                self._push(svc)
                for cal in self.store.calendars():
                    self._pull(svc, cal)
                self.last_ok = self._now()
                self.last_error = ""
                ok = True
            except NotSignedIn as e:
                self.signed_in = False
                self.last_error = str(e)
                ok = False
            except Exception as e:  # network down, quota, etc.
                log.warning("sync failed: %s", e)
                self.last_error = str(e) or type(e).__name__
                ok = False
            self.version += 1
            return ok

    def _sync_calendars(self, svc) -> None:
        token = None
        while True:
            resp = svc.calendarList().list(pageToken=token).execute()
            for c in resp.get("items", []):
                self.store.upsert_calendar(Calendar(
                    id=c["id"], name=c.get("summaryOverride") or c.get("summary", c["id"]),
                    primary=bool(c.get("primary")),
                    read_only=c.get("accessRole") in READ_ONLY_ROLES,
                ))
            token = resp.get("nextPageToken")
            if not token:
                break

    def _push(self, svc) -> None:
        errors = _http_error_types()
        primary = self.store.primary_calendar_id()
        for ev in self.store.dirty():
            cal = ev.calendar_id if ev.calendar_id != "primary" else primary
            try:
                if ev.deleted:
                    if ev.google_id:
                        try:
                            svc.events().delete(calendarId=cal, eventId=ev.google_id).execute()
                        except errors as e:
                            if _status(e) not in (404, 410):
                                raise
                    self.store.purge(ev.id)
                    continue
                body = event_to_google(ev, self.tz_name)
                if ev.google_id:
                    item = svc.events().patch(calendarId=cal, eventId=ev.google_id, body=body).execute()
                else:
                    item = svc.events().insert(calendarId=cal, body=body).execute()
                self.store.upsert(ev.with_changes(
                    calendar_id=cal, google_id=item["id"], etag=item.get("etag"), dirty=False,
                    updated=datetime.fromisoformat(item["updated"].replace("Z", "+00:00"))
                    if item.get("updated") else None))
            except errors as e:
                if _status(e) in (404, 410) and ev.google_id:
                    # Deleted on Google meanwhile: Google wins for deletions.
                    self.store.purge(ev.id)
                elif _status(e) == 403:
                    log.warning("no permission to change %s; dropping local edit", ev.title)
                    self.store.upsert(ev.with_changes(dirty=False))
                else:
                    raise

    def _pull(self, svc, cal: Calendar) -> None:
        errors = _http_error_types()
        token = self.store.sync_token(cal.id)
        try:
            self._pull_pages(svc, cal, token)
        except errors as e:
            if _status(e) == 410 and token:
                log.info("sync token expired for %s; doing a full sync", cal.name)
                self.store.set_sync_token(cal.id, None)
                self.store.remove_calendar_events(cal.id)
                self._pull_pages(svc, cal, None)
            else:
                raise

    def _pull_pages(self, svc, cal: Calendar, token: str | None) -> None:
        page = None
        next_sync = None
        while True:
            kw = {"calendarId": cal.id, "singleEvents": True, "maxResults": 250, "pageToken": page}
            if token:
                kw["syncToken"] = token
            else:
                kw["timeMin"] = (self._now() - PAST_WINDOW).isoformat()
                kw["showDeleted"] = False
            resp = svc.events().list(**kw).execute()
            for item in resp.get("items", []):
                self._apply(item, cal)
            page = resp.get("nextPageToken")
            next_sync = resp.get("nextSyncToken") or next_sync
            if not page:
                break
        self.store.set_sync_token(cal.id, next_sync)

    def _apply(self, item: dict, cal: Calendar) -> None:
        local = self.store.by_google_id(cal.id, item["id"])
        if local is not None and local.dirty:
            return  # unpushed local edit wins
        if item.get("status") == "cancelled":
            if local is not None:
                self.store.purge(local.id)
            return
        ev = google_to_event(item, cal.id, self.tz, cal.read_only)
        if ev is None:
            return
        if local is not None:
            ev = ev.with_changes(id=local.id)
        elif self.store.get(ev.id) is not None and self.store.get(ev.id).google_id not in (None, ev.google_id):
            ev = ev.with_changes(id=Event(title="", start=ev.start, end=ev.end).id)
        self.store.upsert(ev)


def wait_until(pred: Callable[[], bool], timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.01)
    return pred()
