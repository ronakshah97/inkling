"""Decide what to refresh on an E-ink panel.

The planner diffs the new frame against what the panel shows, finds the
changed tiles, merges them into a few rectangles, and picks a waveform.
After enough partial updates it schedules a full flash to clear ghosting.
"""

from __future__ import annotations

from PIL import Image, ImageChops

from .base import Mode, Rect, Update, quantize16


def _merge(rects: list[Rect], gap: int) -> list[Rect]:
    rects = sorted(rects)
    changed = True
    while changed:
        changed = False
        out: list[Rect] = []
        for r in rects:
            for i, o in enumerate(out):
                if (r[0] <= o[2] + gap and o[0] <= r[2] + gap
                        and r[1] <= o[3] + gap and o[1] <= r[3] + gap):
                    out[i] = (min(r[0], o[0]), min(r[1], o[1]), max(r[2], o[2]), max(r[3], o[3]))
                    changed = True
                    break
            else:
                out.append(r)
        rects = out
    return rects


class RefreshPlanner:
    def __init__(self, width: int, height: int, tile: int = 48,
                 full_every: int = 12, full_area_ratio: float = 0.6,
                 max_rects: int = 6):
        self.width = width
        self.height = height
        self.tile = tile
        self.full_every = full_every
        self.full_area_ratio = full_area_ratio
        self.max_rects = max_rects
        self.current: Image.Image | None = None
        self.partials_since_full = 0

    def changed_rects(self, new: Image.Image) -> list[Rect]:
        if self.current is None:
            return [(0, 0, self.width, self.height)]
        diff = ImageChops.difference(self.current, new)
        bbox = diff.getbbox()
        if bbox is None:
            return []
        t = self.tile
        rects: list[Rect] = []
        x0b, y0b, x1b, y1b = bbox
        for ty in range(y0b // t * t, y1b, t):
            for tx in range(x0b // t * t, x1b, t):
                box = (tx, ty, min(tx + t, self.width), min(ty + t, self.height))
                if diff.crop(box).getbbox() is not None:
                    rects.append(box)
        rects = _merge(rects, gap=t)
        while len(rects) > self.max_rects:
            rects = _merge(rects, gap=t * 4)
            if len(rects) > self.max_rects:
                rects = [_bounding(rects)]
        return rects

    def plan(self, frame: Image.Image, mode: Mode = Mode.QUALITY,
             force_full: bool = False) -> tuple[Image.Image, list[Update]]:
        """Return the quantized frame and the updates needed to show it."""
        q = quantize16(frame)
        rects = self.changed_rects(q)
        area = sum((r[2] - r[0]) * (r[3] - r[1]) for r in rects)
        full = (
            force_full
            or self.current is None
            or mode == Mode.FULL
            or self.partials_since_full + 1 >= self.full_every
            or area >= self.full_area_ratio * self.width * self.height and mode != Mode.FAST
        )
        if not rects and not force_full:
            return q, []
        if full:
            updates = [Update((0, 0, self.width, self.height), Mode.FULL)]
            self.partials_since_full = 0
        else:
            updates = [Update(r, mode) for r in rects]
            self.partials_since_full += 1
        self.current = q
        return q, updates

    def note_external_change(self, frame: Image.Image) -> None:
        """The panel was painted outside the planner (live ink)."""
        self.current = quantize16(frame)


def _bounding(rects: list[Rect]) -> Rect:
    return (min(r[0] for r in rects), min(r[1] for r in rects),
            max(r[2] for r in rects), max(r[3] for r in rects))
