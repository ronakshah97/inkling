"""Read a pen tablet (Huion, Wacom, any EMR digitizer) on Linux via evdev.

Runs a reader thread that turns raw kernel events into PenEvents in screen
coordinates and puts them on a queue the app drains each tick.

The reader needs permission to read /dev/input/event*: add your user to the
``input`` group (``sudo usermod -aG input $USER``) and log in again.
"""

from __future__ import annotations

import logging
import queue
import threading
import time

from .calibration import Calibration
from .events import PenEvent, PenPhase

log = logging.getLogger(__name__)

try:
    from evdev import InputDevice, ecodes, list_devices
except ImportError:  # pragma: no cover - not Linux / extra not installed
    InputDevice = None  # type: ignore[assignment]
    ecodes = None  # type: ignore[assignment]
    list_devices = None  # type: ignore[assignment]


def find_pen_device(name_hint: str = ""):
    """Return the first input device that reports pen pressure."""
    if InputDevice is None:
        raise RuntimeError("python-evdev is not installed (pip install inkling[pen])")
    hint = name_hint.lower()
    candidates = []
    for path in list_devices():
        dev = InputDevice(path)
        caps = dev.capabilities()
        abs_codes = [c[0] if isinstance(c, tuple) else c for c in caps.get(ecodes.EV_ABS, [])]
        keys = caps.get(ecodes.EV_KEY, [])
        if ecodes.ABS_PRESSURE in abs_codes and ecodes.BTN_TOOL_PEN in keys:
            if not hint or hint in dev.name.lower():
                candidates.append(dev)
    if not candidates:
        raise RuntimeError("No pen tablet found. Is the Huion plugged in, and are you in the 'input' group?")
    return candidates[0]


class PenDecoder:
    """Turns a stream of (type, code, value, timestamp) kernel events into
    PenEvents. Separate from the device so it can be tested without hardware.
    """

    def __init__(self, calibration: Calibration, max_pressure: int,
                 pressure_threshold: float = 0.02):
        self.cal = calibration
        self.max_pressure = max(1, max_pressure)
        self.threshold = pressure_threshold
        self.raw_x = 0
        self.raw_y = 0
        self.raw_p = 0
        self.in_range = False
        self.touching = False
        self.eraser = False
        self._dirty = False

    def feed(self, etype: int, code: int, value: int, t: float) -> list[PenEvent]:
        E = ecodes
        out: list[PenEvent] = []
        if etype == E.EV_ABS:
            if code == E.ABS_X:
                self.raw_x = value
            elif code == E.ABS_Y:
                self.raw_y = value
            elif code == E.ABS_PRESSURE:
                self.raw_p = value
            self._dirty = True
        elif etype == E.EV_KEY:
            if code in (E.BTN_TOOL_PEN, E.BTN_TOOL_RUBBER):
                if value:
                    self.in_range = True
                    self.eraser = code == E.BTN_TOOL_RUBBER
                else:
                    if self.touching:
                        out.append(self._event(PenPhase.UP, t, 0.0))
                        self.touching = False
                    self.in_range = False
                    out.append(self._event(PenPhase.AWAY, t, 0.0))
                    self.eraser = False
            elif code == E.BTN_STYLUS:
                # Side button held = eraser while writing.
                self.eraser = bool(value)
            self._dirty = True
        elif etype == E.EV_SYN and code == E.SYN_REPORT and self._dirty:
            self._dirty = False
            p = self.raw_p / self.max_pressure
            if p >= self.threshold and not self.touching:
                self.touching = True
                out.append(self._event(PenPhase.DOWN, t, p))
            elif p >= self.threshold:
                out.append(self._event(PenPhase.MOVE, t, p))
            elif self.touching:
                self.touching = False
                out.append(self._event(PenPhase.UP, t, 0.0))
            elif self.in_range:
                out.append(self._event(PenPhase.HOVER, t, 0.0))
        return out

    def _event(self, phase: PenPhase, t: float, p: float) -> PenEvent:
        x, y = self.cal.map(self.raw_x, self.raw_y)
        return PenEvent(phase, x, y, p, t, self.eraser)


class EvdevPen:
    def __init__(self, calibration: Calibration | None = None, device=None,
                 name_hint: str = "", screen_px: tuple[int, int] = (1872, 1404)):
        from .calibration import ED103TC2_MM, HUION_INSPIROY_2L_MM

        self.device = device or find_pen_device(name_hint)
        absinfo = dict(self.device.capabilities(absinfo=True)[ecodes.EV_ABS])
        self.max_x = absinfo[ecodes.ABS_X].max
        self.max_y = absinfo[ecodes.ABS_Y].max
        max_p = absinfo[ecodes.ABS_PRESSURE].max
        cal = calibration or Calibration.centered(
            (self.max_x, self.max_y), HUION_INSPIROY_2L_MM, ED103TC2_MM, screen_px)
        self.decoder = PenDecoder(cal, max_p)
        self.queue: "queue.Queue[PenEvent]" = queue.Queue()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="pen-reader", daemon=True)
        log.info("pen: %s (max x=%d y=%d p=%d)", self.device.name, self.max_x, self.max_y, max_p)

    def set_calibration(self, cal: Calibration) -> None:
        self.decoder.cal = cal

    def start(self) -> "EvdevPen":
        self._thread.start()
        return self

    def _run(self) -> None:
        try:
            for ev in self.device.read_loop():
                if self._stop.is_set():
                    break
                for pe in self.decoder.feed(ev.type, ev.code, ev.value, time.monotonic()):
                    self.queue.put(pe)
        except OSError as e:
            log.error("pen device lost: %s", e)

    def poll(self) -> list[PenEvent]:
        out = []
        while True:
            try:
                out.append(self.queue.get_nowait())
            except queue.Empty:
                return out

    def close(self) -> None:
        self._stop.set()
        try:
            self.device.close()
        except Exception:
            pass
