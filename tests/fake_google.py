"""An in-memory stand-in for the Google Calendar v3 API client.

Implements just the calls Inkling makes, with Google's sync-token semantics:
a list without a token returns everything plus a token; a list with a token
returns only what changed since (deleted events come back as "cancelled").
"""

from __future__ import annotations

import itertools
from datetime import datetime, timezone

import httplib2
from googleapiclient.errors import HttpError


def http_error(status: int) -> HttpError:
    return HttpError(httplib2.Response({"status": status}), b"{}")


class _Req:
    def __init__(self, fn):
        self.fn = fn

    def execute(self):
        return self.fn()


class FakeGoogle:
    def __init__(self):
        self.calendars = {
            "me@example.com": {"id": "me@example.com", "summary": "Me", "primary": True, "accessRole": "owner"},
            "holidays": {"id": "holidays", "summary": "Holidays", "accessRole": "reader"},
        }
        self.events: dict[str, dict[str, dict]] = {c: {} for c in self.calendars}
        self.changes: list[tuple[int, str, str]] = []  # (seq, cal, event_id)
        self._seq = itertools.count(1)
        self._ids = itertools.count(1)
        self.seq = 0
        self.expired_tokens: set[str] = set()
        self.calls: list[str] = []
        self.fail_next: int | None = None
        self.page_size = 2  # force paging

    # -- helpers used by tests to change things "on the phone" --
    def _touch(self, cal, eid):
        self.seq = next(self._seq)
        self.changes.append((self.seq, cal, eid))

    def add(self, cal, summary, start, end, all_day=False, **extra):
        eid = f"g{next(self._ids)}"
        item = {"id": eid, "status": "confirmed", "summary": summary,
                "updated": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "etag": f'"{eid}-1"', **extra}
        if all_day:
            item["start"], item["end"] = {"date": start}, {"date": end}
        else:
            item["start"], item["end"] = {"dateTime": start}, {"dateTime": end}
        self.events[cal][eid] = item
        self._touch(cal, eid)
        return item

    def cancel(self, cal, eid):
        self.events[cal][eid] = {"id": eid, "status": "cancelled"}
        self._touch(cal, eid)

    # -- API surface --
    def calendarList(self):
        return self

    def events_api(self):
        return self

    def list(self, pageToken=None, **kw):
        if "calendarId" not in kw:
            self.calls.append("calendarList.list")
            return _Req(lambda: {"items": list(self.calendars.values())})
        return _Req(lambda: self._list_events(pageToken=pageToken, **kw))

    def _check_fail(self):
        if self.fail_next:
            s, self.fail_next = self.fail_next, None
            raise http_error(s)

    def _list_events(self, calendarId, pageToken=None, syncToken=None, **kw):
        self.calls.append(f"events.list:{calendarId}:{'inc' if syncToken else 'full'}")
        self._check_fail()
        if syncToken in self.expired_tokens:
            raise http_error(410)
        evs = self.events[calendarId]
        if syncToken:
            since = int(syncToken.split(":")[1])
            ids = list(dict.fromkeys(e for s, c, e in self.changes if c == calendarId and s > since))
            items = [evs[i] for i in ids]
        else:
            items = [e for e in evs.values() if e.get("status") != "cancelled"]
        start = int(pageToken or 0)
        page = items[start:start + self.page_size]
        resp = {"items": page}
        if start + self.page_size < len(items):
            resp["nextPageToken"] = str(start + self.page_size)
        else:
            resp["nextSyncToken"] = f"{calendarId}:{self.seq}"
        return resp

    def insert(self, calendarId, body):
        def go():
            self.calls.append(f"events.insert:{calendarId}")
            self._check_fail()
            if self.calendars[calendarId]["accessRole"] == "reader":
                raise http_error(403)
            item = self.add(calendarId, body["summary"], None, None)
            item.update({k: v for k, v in body.items()})
            return dict(item)
        return _Req(go)

    def patch(self, calendarId, eventId, body):
        def go():
            self.calls.append(f"events.patch:{calendarId}:{eventId}")
            self._check_fail()
            item = self.events[calendarId].get(eventId)
            if item is None or item.get("status") == "cancelled":
                raise http_error(404)
            item.update(body)
            self._touch(calendarId, eventId)
            return dict(item)
        return _Req(go)

    def delete(self, calendarId, eventId):
        def go():
            self.calls.append(f"events.delete:{calendarId}:{eventId}")
            self._check_fail()
            if eventId not in self.events[calendarId]:
                raise http_error(404)
            self.cancel(calendarId, eventId)
            return {}
        return _Req(go)


class FakeService:
    """Mimics ``build('calendar','v3')``: .calendarList() and .events()."""

    def __init__(self, g: FakeGoogle):
        self.g = g

    def calendarList(self):
        return self.g

    def events(self):
        return self.g
