"""Display interface and E-ink helpers.

Every backend takes full 8-bit grayscale frames. The app never talks to a
panel directly: it hands a new frame to the RefreshPlanner, which decides
which rectangles changed and which waveform each needs.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from PIL import Image

Rect = tuple[int, int, int, int]  # x0, y0, x1, y1 (exclusive)


class Mode(str, Enum):
    PEN = "pen"          # fastest, black/white only, for live ink
    FAST = "fast"        # quick partial update, some ghosting (page turns)
    QUALITY = "quality"  # partial update with full grays
    FULL = "full"        # whole-screen flash; clears ghosting


@dataclass(frozen=True)
class Update:
    rect: Rect
    mode: Mode


class Display(Protocol):
    width: int
    height: int

    def show(self, frame: Image.Image, updates: list[Update]) -> None:
        """Push ``frame`` (the whole new screen) to the panel, refreshing
        only the given rectangles with the given modes."""

    def draw_pen(self, segment_img: Image.Image, rect: Rect) -> None:
        """Fast-path: paint a small patch of fresh ink immediately."""

    def close(self) -> None: ...


def quantize16(img: Image.Image) -> Image.Image:
    """Snap an 8-bit grayscale image to the panel's 16 gray levels."""
    img = img.convert("L")
    lut = [min(255, round(v / 17) * 17) for v in range(256)]
    return img.point(lut)
