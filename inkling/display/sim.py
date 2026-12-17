"""E-ink simulator window for an ordinary monitor (pygame).

Shows the calendar at the panel's real resolution (scaled to fit), in 16
grays, and imitates E-ink refresh behaviour so timing problems show up
before the real panel arrives:

* FULL  : black flash, white flash, then the image (~450 ms)
* QUALITY partial : region updates after ~260 ms
* FAST partial : region updates after ~120 ms
* PEN : immediate

The mouse acts as the pen (left button = write, right button = eraser) and a
click without movement is a tap. With a Huion tablet attached, use the
``--input huion`` option instead and the mouse still works for taps.
"""

from __future__ import annotations

import os
import time

from PIL import Image

from ..input.events import InputEvent, PenEvent, PenPhase, Quit, Swipe, Tap
from .base import Mode, Rect, Update

DELAYS = {Mode.FAST: 0.12, Mode.QUALITY: 0.26, Mode.FULL: 0.15, Mode.PEN: 0.0}


class PygameDisplay:
    def __init__(self, width: int, height: int, scale: float | None = None,
                 simulate_timing: bool = True, title: str = "Inkling (E-ink simulator)"):
        import pygame

        self.pg = pygame
        self.width = width
        self.height = height
        pygame.init()
        if scale is None:
            info = pygame.display.Info()
            sw, sh = info.current_w or 1600, info.current_h or 1000
            scale = min(1.0, 0.92 * sw / width, 0.88 * sh / height)
        self.scale = scale
        self.win_size = (int(width * scale), int(height * scale))
        self.screen = pygame.display.set_mode(self.win_size)
        pygame.display.set_caption(title)
        self.simulate_timing = simulate_timing and os.environ.get("SDL_VIDEODRIVER") != "dummy"
        self.frame = Image.new("L", (width, height), 255)
        self._mouse_down_at: tuple[float, float, float] | None = None
        self._mouse_moved = False
        self._eraser = False
        self._repaint((0, 0, width, height))

    # ---- output ---------------------------------------------------------------
    def _blit(self, img: Image.Image, rect: Rect) -> None:
        pg = self.pg
        x0, y0, x1, y1 = rect
        s = self.scale
        tx0, ty0 = int(x0 * s), int(y0 * s)
        tx1, ty1 = max(tx0 + 1, int(x1 * s)), max(ty0 + 1, int(y1 * s))
        small = img.resize((tx1 - tx0, ty1 - ty0), Image.Resampling.BOX).convert("RGB")
        surf = pg.image.frombytes(small.tobytes(), small.size, "RGB")
        self.screen.blit(surf, (tx0, ty0))
        pg.display.update(pg.Rect(tx0, ty0, tx1 - tx0, ty1 - ty0))

    def _repaint(self, rect: Rect) -> None:
        self._blit(self.frame.crop(rect), rect)

    def _flash(self, rect: Rect, value: int) -> None:
        self._blit(Image.new("L", (rect[2] - rect[0], rect[3] - rect[1]), value), rect)

    def show(self, frame: Image.Image, updates: list[Update]) -> None:
        for u in updates:
            if self.simulate_timing:
                if u.mode == Mode.FULL:
                    self._flash(u.rect, 0)
                    time.sleep(DELAYS[Mode.FULL])
                    self._flash(u.rect, 255)
                    time.sleep(DELAYS[Mode.FULL])
                else:
                    time.sleep(DELAYS[u.mode])
            self.frame.paste(frame.crop(u.rect), u.rect[:2])
            self._repaint(u.rect)

    def draw_pen(self, segment_img: Image.Image, rect: Rect) -> None:
        self.frame.paste(segment_img, rect[:2])
        self._repaint(rect)

    # ---- input (mouse as pen) ------------------------------------------------
    def poll(self) -> list[InputEvent]:
        pg = self.pg
        out: list[InputEvent] = []
        now = time.monotonic()
        s = self.scale
        for e in pg.event.get():
            if e.type == pg.QUIT or (e.type == pg.KEYDOWN and e.key == pg.K_ESCAPE):
                out.append(Quit(now))
            elif e.type == pg.KEYDOWN and e.key in (pg.K_LEFT, pg.K_RIGHT):
                out.append(Swipe(300 if e.key == pg.K_LEFT else -300, 0, now))
            elif e.type == pg.MOUSEBUTTONDOWN and e.button in (1, 3):
                x, y = e.pos[0] / s, e.pos[1] / s
                self._mouse_down_at = (x, y, now)
                self._mouse_moved = False
                self._eraser = e.button == 3
                out.append(PenEvent(PenPhase.DOWN, x, y, 0.6, now, self._eraser))
            elif e.type == pg.MOUSEMOTION and self._mouse_down_at is not None:
                x, y = e.pos[0] / s, e.pos[1] / s
                if abs(x - self._mouse_down_at[0]) + abs(y - self._mouse_down_at[1]) > 6:
                    self._mouse_moved = True
                out.append(PenEvent(PenPhase.MOVE, x, y, 0.6, now, self._eraser))
            elif e.type == pg.MOUSEBUTTONUP and e.button in (1, 3) and self._mouse_down_at:
                x, y = e.pos[0] / s, e.pos[1] / s
                out.append(PenEvent(PenPhase.UP, x, y, 0.0, now, self._eraser))
                self._mouse_down_at = None
        return out

    def close(self) -> None:
        self.pg.quit()
