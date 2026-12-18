import json
import threading
import urllib.error
import urllib.request
from datetime import date

from PIL import Image

from inkling.display.base import Mode, Update
from inkling.display.web import WebDisplay
from inkling.input.events import PenEvent, PenPhase
from inkling.ui.state import View

from .test_app import make_app, tap_hit


def get(url, data=None):
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET",
                                 headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status, dict(r.headers), r.read()


def test_key_page_frames_and_input():
    d = WebDisplay(1872, 1404, host="127.0.0.1", port=0, key="secret")
    base = f"http://127.0.0.1:{d.port}"
    try:
        try:
            get(base + "/?k=wrong")
            raise AssertionError("expected 403")
        except urllib.error.HTTPError as e:
            assert e.code == 403
        status, _, body = get(base + "/?k=secret")
        assert status == 200 and b"const W=1872,H=1404" in body

        d.ink_rect = lambda: (10, 20, 30, 40)
        result = {}

        def wait_frame():  # long-poll starts before the frame exists
            result["r"] = get(base + "/frame?k=secret&v=0")

        t = threading.Thread(target=wait_frame)
        t.start()
        d.show(Image.new("L", (1872, 1404), 255), [Update((0, 0, 1872, 1404), Mode.FULL)])
        t.join(5)
        status, headers, png = result["r"]
        assert status == 200 and png[:4] == b"\x89PNG"
        assert headers["X-Version"] == "1" and headers["X-Ink"] == "10,20,30,40"

        batch = {"s": 3, "e": [["d", 100, 200, 0.5, 0], ["m", 110.5, 205, 0.7, 0], ["u", 120, 210, 0, 0],
                               ["x", 1, 1, 1, 0], ["m", -50, 99999, 9, 0]]}
        status, _, _ = get(base + "/input?k=secret", json.dumps(batch).encode())
        assert status == 204
        evs = d.poll()
        assert [e.phase for e in evs] == [PenPhase.DOWN, PenPhase.MOVE, PenPhase.UP, PenPhase.MOVE]
        assert (evs[1].x, evs[1].y, evs[1].pressure) == (110.5, 205, 0.7)
        assert (evs[3].x, evs[3].y, evs[3].pressure) == (0, 1403, 1.0)  # clamped to the panel
        d.show(Image.new("L", (1872, 1404), 255), [])
        _, headers, _ = get(base + "/frame?k=secret&v=1")
        assert headers["X-Seq"] == "3"  # this frame has seen that batch
    finally:
        d.close()


def test_whole_flow_through_the_web_display(clock):
    """Open a day, write, convert and save, with every stroke arriving over HTTP."""
    app = make_app(clock, ["Dentist 3pm"])
    d = WebDisplay(app.settings.width, app.settings.height, host="127.0.0.1", port=0, key="k", clock=clock)
    app.display = d
    d.attach(app)
    base = f"http://127.0.0.1:{d.port}"

    def send(events, s):
        get(base + "/input?k=k", json.dumps({"s": s, "e": events}).encode())
        for ev in d.poll():
            app.handle(ev)
        app.tick()

    try:
        app.render(Mode.FULL)
        hit = next(h for h in app.hits if h.action == "open_day" and h.arg == date(2026, 12, 17))
        cx, cy = (hit.rect[0] + hit.rect[2]) / 2, (hit.rect[1] + hit.rect[3]) / 2
        send([["d", cx, cy, 0.5, 0], ["u", cx, cy, 0, 0]], 1)
        assert app.state.view == View.DAY
        send([["d", 700, 330, 0.5, 0]] + [["m", 700 + i * 20, 330 + (i % 3) * 8, 0.6, 0] for i in range(20)]
             + [["u", 1100, 330, 0, 0]], 2)
        assert len(app.ink.strokes) == 1
        _, headers, _ = get(base + f"/frame?k=k&v=0")
        assert headers["X-Ink"]  # the day page tells the browser where ink goes
        tap_hit(app, "convert")
        assert app.state.view == View.REVIEW and app.state.draft.title == "Dentist"
        tap_hit(app, "save")
        assert [e.title for e in app.store.on_day(date(2026, 12, 17), app.tz)] == ["Dentist"]
    finally:
        d.close()
