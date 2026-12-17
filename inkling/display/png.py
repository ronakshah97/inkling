"""Headless display that records frames (tests, screenshots, CI)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from .base import Rect, Update


class PngDisplay:
    def __init__(self, width: int, height: int, out_dir: str | Path | None = None):
        self.width = width
        self.height = height
        self.out_dir = Path(out_dir) if out_dir else None
        if self.out_dir:
            self.out_dir.mkdir(parents=True, exist_ok=True)
        self.frame = Image.new("L", (width, height), 255)
        self.history: list[list[Update]] = []
        self.pen_patches = 0
        self._n = 0

    def show(self, frame: Image.Image, updates: list[Update]) -> None:
        for u in updates:
            self.frame.paste(frame.crop(u.rect), u.rect[:2])
        self.history.append(list(updates))
        if self.out_dir and updates:
            self._n += 1
            self.frame.save(self.out_dir / f"frame_{self._n:04d}.png")

    def draw_pen(self, segment_img: Image.Image, rect: Rect) -> None:
        self.frame.paste(segment_img, rect[:2])
        self.pen_patches += 1

    def save(self, path: str | Path) -> None:
        self.frame.save(path)

    def close(self) -> None:
        pass
