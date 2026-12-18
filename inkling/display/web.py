"""Show Inkling on a tablet's web browser, and take its pen as input.

``inkling run --display web`` keeps everything in this process (screens, ink,
handwriting recognition, saving, Google sync) and serves only pictures of the
screen to a browser on the same network, such as Safari on an iPad. The
browser sends pen and finger strokes back in panel coordinates, and draws a
quick local echo of fresh ink so writing feels immediate.

The link carries a random key, so other people on the network can't open
your calendar without it.
"""

from __future__ import annotations

import io
import json
import logging
import queue
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from typing import Callable
from urllib.parse import parse_qs, urlparse

from PIL import Image

from ..input.events import InputEvent, PenEvent, PenPhase
from .base import Rect, Update, quantize16

log = logging.getLogger(__name__)

_PHASES = {"d": PenPhase.DOWN, "m": PenPhase.MOVE, "u": PenPhase.UP}


def lan_addresses() -> list[str]:
    """This computer's addresses on the local network (best guess first)."""
    found: list[str] = []
    try:  # the address used to reach the internet is usually the Wi-Fi one
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # TEST-NET address: nothing is sent
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in found and not ip.startswith("127."):
                found.append(ip)
    except OSError:
        pass
    return found or ["127.0.0.1"]


class WebDisplay:
    def __init__(self, width: int, height: int, host: str = "0.0.0.0", port: int = 8080,
                 key: str | None = None, clock: Callable[[], float] = time.monotonic):
        self.width, self.height = width, height
        self.clock = clock  # must match the app's clock (pen-up times drive auto-convert)
        self.key = key or secrets.token_urlsafe(9)
        self.ink_rect: Callable[[], Rect | None] = lambda: None
        self._png = b""
        self._version = 0
        self._frame_seq = 0      # last input batch the current frame has seen
        self._seen_seq = 0       # last input batch handed to the app
        self._cond = threading.Condition()
        self._events: queue.Queue[tuple[int, InputEvent]] = queue.Queue()
        self._page = (resources.files("inkling") / "display" / "web_page.html").read_text("utf-8")
        self._server = ThreadingHTTPServer((host, port), self._handler())
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, name="inkling-web",
                                        daemon=True)
        self._thread.start()

    # ---- Display protocol --------------------------------------------------
    def show(self, frame: Image.Image, updates: list[Update]) -> None:
        buf = io.BytesIO()
        quantize16(frame).save(buf, "PNG", compress_level=1)
        with self._cond:
            self._png = buf.getvalue()
            self._version += 1
            self._frame_seq = self._seen_seq
            self._cond.notify_all()

    def draw_pen(self, segment_img: Image.Image, rect: Rect) -> None:
        pass  # the browser draws its own echo of fresh ink

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    # ---- input -------------------------------------------------------------
    def poll(self) -> list[InputEvent]:
        out = []
        while True:
            try:
                seq, ev = self._events.get_nowait()
            except queue.Empty:
                break
            out.append(ev)
            self._seen_seq = max(self._seen_seq, seq)
        return out

    def feed(self, seq: int, batch: list) -> None:
        """Queue one batch of strokes from the browser: [phase, x, y, pressure, eraser]."""
        now = self.clock()
        for item in batch:
            phase = _PHASES.get(str(item[0]))
            if phase is None:
                continue
            x = min(max(float(item[1]), 0.0), self.width - 1)
            y = min(max(float(item[2]), 0.0), self.height - 1)
            p = min(max(float(item[3]), 0.0), 1.0)
            self._events.put((seq, PenEvent(phase, x, y, p, now, bool(item[4]) if len(item) > 4 else False)))

    def attach(self, app) -> None:
        """Tell the browser where the writing area is, so it echoes ink only there."""
        from ..ui import screens
        from ..ui.state import View

        self.ink_rect = lambda: (screens.day_layout(app.sc)["canvas"]
                                 if app.state.view == View.DAY else None)

    def urls(self) -> list[str]:
        return [f"http://{ip}:{self.port}/?k={self.key}" for ip in lan_addresses()]

    # ---- HTTP --------------------------------------------------------------
    def _handler(self):
        disp = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "Inkling"

            def log_message(self, fmt, *args):  # quiet: log at debug only
                log.debug("web: " + fmt, *args)

            def _ok_key(self, qs) -> bool:
                if secrets.compare_digest(qs.get("k", [""])[0], disp.key):
                    return True
                self._send(403, b"Open the link shown where Inkling is running.", "text/plain; charset=utf-8")
                return False

            def _send(self, code, body: bytes, ctype: str, headers: dict | None = None):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                url = urlparse(self.path)
                qs = parse_qs(url.query)
                if url.path == "/favicon.ico":
                    return self._send(404, b"", "text/plain")
                if not self._ok_key(qs):
                    return
                if url.path == "/":
                    page = disp._page.replace("__W__", str(disp.width)).replace("__H__", str(disp.height))
                    return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
                if url.path == "/frame":
                    try:
                        have = int(qs.get("v", ["0"])[0])
                    except ValueError:
                        have = 0
                    with disp._cond:
                        disp._cond.wait_for(lambda: disp._version != have, timeout=20)
                        png, ver, seq = disp._png, disp._version, disp._frame_seq
                    rect = disp.ink_rect()
                    return self._send(200, png, "image/png", {
                        "X-Version": str(ver), "X-Seq": str(seq),
                        "X-Ink": ",".join(str(int(v)) for v in rect) if rect else "",
                    })
                self._send(404, b"Not found", "text/plain")

            def do_POST(self):
                url = urlparse(self.path)
                qs = parse_qs(url.query)
                if not self._ok_key(qs):
                    return
                if url.path != "/input":
                    return self._send(404, b"Not found", "text/plain")
                n = int(self.headers.get("Content-Length", "0") or 0)
                if n > 1_000_000:
                    return self._send(413, b"Too large", "text/plain")
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                    disp.feed(int(body.get("s", 0)), list(body.get("e", []))[:5000])
                except (ValueError, TypeError, IndexError):
                    return self._send(400, b"Bad input", "text/plain")
                self._send(204, b"", "text/plain")

        return Handler
