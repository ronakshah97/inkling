"""Pen calibration: tap four targets, save the fitted mapping."""

from __future__ import annotations

import time

from PIL import ImageDraw

from .config import Settings
from .display.base import Mode, Update
from .display.base import quantize16
from .input.calibration import Calibration
from .input.events import PenPhase
from .ui.theme import Scale, font, new_canvas


def targets(width: int, height: int, inset: int = 120) -> list[tuple[int, int]]:
    return [(inset, inset), (width - inset, inset), (width - inset, height - inset), (inset, height - inset)]


def run_calibration(settings: Settings, display_kind: str = "sim") -> int:
    from .display.sim import PygameDisplay
    from .input.evdev_pen import EvdevPen

    w, h = settings.width, settings.height
    disp = PygameDisplay(w, h, simulate_timing=False, title="Inkling pen calibration")
    pen = EvdevPen(Calibration(), screen_px=(w, h)).start()  # identity: raw tablet units
    sc = Scale(w, h)
    raw_pts, screen_pts = [], []
    try:
        for i, (tx, ty) in enumerate(targets(w, h)):
            img, d = new_canvas(sc)
            d.text((w / 2, h / 2), f"Tap the centre of the cross with the pen ({i + 1} of 4)",
                   font=font(sc.u(26), True), fill=0, anchor="mm")
            r = sc.u(40)
            d.line([(tx - r, ty), (tx + r, ty)], fill=0, width=4)
            d.line([(tx, ty - r), (tx, ty + r)], fill=0, width=4)
            d.ellipse([tx - r // 2, ty - r // 2, tx + r // 2, ty + r // 2], outline=0, width=3)
            disp.show(quantize16(img), [Update((0, 0, w, h), Mode.FULL)])
            got = None
            while got is None:
                for ev in disp.poll():
                    if getattr(ev, "phase", None) is None and type(ev).__name__ == "Quit":
                        return 1
                for ev in pen.poll():
                    if ev.phase == PenPhase.DOWN:
                        got = (ev.x, ev.y)
                time.sleep(0.01)
            raw_pts.append(got)
            screen_pts.append((tx, ty))
            time.sleep(0.4)
        cal = Calibration.fit(raw_pts, screen_pts)
        cal.save(settings.calibration_path)
        print(f"Saved calibration to {settings.calibration_path}")
        return 0
    finally:
        pen.close()
        disp.close()
