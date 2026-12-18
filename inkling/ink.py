"""Handwriting captured from the pen.

Ink only lives in memory while the person writes and reviews; it is cleared
when the event is saved or discarded.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from PIL import Image, ImageDraw


@dataclass(frozen=True)
class Point:
    x: float
    y: float
    pressure: float = 1.0  # 0..1
    t: float = 0.0  # seconds


@dataclass
class Stroke:
    points: list[Point] = field(default_factory=list)

    def bbox(self) -> tuple[float, float, float, float]:
        xs = [p.x for p in self.points]
        ys = [p.y for p in self.points]
        return min(xs), min(ys), max(xs), max(ys)

    def near(self, x: float, y: float, radius: float) -> bool:
        pts = self.points
        if len(pts) == 1:
            return math.hypot(pts[0].x - x, pts[0].y - y) <= radius
        for a, b in zip(pts, pts[1:]):
            if _seg_dist(x, y, a.x, a.y, b.x, b.y) <= radius:
                return True
        return False


def _seg_dist(px, py, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def pen_width(pressure: float, base: float = 4.0) -> float:
    """Stroke width in screen pixels for a pressure reading."""
    return max(1.5, base * (0.45 + 0.85 * max(0.0, min(1.0, pressure))))


class InkPage:
    """The strokes written on one day page, with undo."""

    def __init__(self) -> None:
        self.strokes: list[Stroke] = []
        self._current: Stroke | None = None
        self._undo: list[list[Stroke]] = []
        self.last_pen_up: float | None = None

    # ---- capture ----------------------------------------------------------
    def pen_down(self, p: Point) -> None:
        self._current = Stroke([p])

    def pen_move(self, p: Point) -> None:
        if self._current is not None:
            self._current.points.append(p)

    def pen_up(self, p: Point | None = None) -> Stroke | None:
        s = self._current
        self._current = None
        if s is None:
            return None
        if p is not None and (p.x, p.y) != (s.points[-1].x, s.points[-1].y):
            s.points.append(p)
        self._snapshot()
        self.strokes.append(s)
        self.last_pen_up = s.points[-1].t
        return s

    @property
    def writing(self) -> bool:
        return self._current is not None

    @property
    def current(self) -> Stroke | None:
        return self._current

    def _snapshot(self) -> None:
        self._undo.append(list(self.strokes))
        del self._undo[:-50]

    def erase_at(self, x: float, y: float, radius: float = 18) -> int:
        keep = [s for s in self.strokes if not s.near(x, y, radius)]
        removed = len(self.strokes) - len(keep)
        if removed:
            self._snapshot()
            self.strokes = keep
        return removed

    def undo(self) -> bool:
        if not self._undo:
            return False
        self.strokes = self._undo.pop()
        return True

    def clear(self) -> None:
        if self.strokes:
            self._snapshot()
        self.strokes = []
        self._current = None

    def wipe(self) -> None:
        """Forget everything, including undo history (after save/discard)."""
        self.strokes = []
        self._current = None
        self._undo = []
        self.last_pen_up = None

    @property
    def empty(self) -> bool:
        return not self.strokes

    # ---- geometry -----------------------------------------------------------
    def bbox(self) -> tuple[float, float, float, float] | None:
        if not self.strokes:
            return None
        boxes = [s.bbox() for s in self.strokes]
        return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes))

    def lines(self) -> list[list[Stroke]]:
        """Group strokes into lines of writing, top to bottom.

        A stroke joins a line when its vertical centre falls inside the line's
        band (grown by a margin); otherwise it starts a new line. Dots and
        crossbars are small, so they join whatever line they overlap.
        """
        if not self.strokes:
            return []
        heights = sorted(s.bbox()[3] - s.bbox()[1] for s in self.strokes)
        typical = max(12.0, heights[len(heights) // 2])
        center = lambda s: (s.bbox()[1] + s.bbox()[3]) / 2  # noqa: E731
        big = sorted((s for s in self.strokes if s.bbox()[3] - s.bbox()[1] >= 0.4 * typical), key=center)
        small = [s for s in self.strokes if s.bbox()[3] - s.bbox()[1] < 0.4 * typical]
        bands: list[dict] = []
        for s in big:
            x0, y0, x1, y1 = s.bbox()
            cy = (y0 + y1) / 2
            for b in bands:
                margin = 0.35 * typical
                if b["top"] - margin <= cy <= b["bottom"] + margin:
                    b["strokes"].append(s)
                    if (y1 - y0) < 2.5 * typical:
                        b["top"] = min(b["top"], y0)
                        b["bottom"] = max(b["bottom"], y1)
                    break
            else:
                bands.append({"top": y0, "bottom": y1, "strokes": [s]})
        # Dots, dashes and crossbars join the nearest line.
        for s in small:
            cy = center(s)

            def dist(b):
                return 0.0 if b["top"] <= cy <= b["bottom"] else min(abs(cy - b["top"]), abs(cy - b["bottom"]))

            near = min(bands, key=dist, default=None)
            if near is not None and dist(near) <= 1.2 * typical:
                near["strokes"].append(s)
            else:
                x0, y0, x1, y1 = s.bbox()
                bands.append({"top": y0, "bottom": y1, "strokes": [s]})
        # A band that sits mostly inside another (a descender or a loose piece
        # of a letter) belongs to it. Lines that merely touch stay apart.
        def extent(b):
            boxes = [s.bbox() for s in b["strokes"]]
            return min(x[1] for x in boxes), max(x[3] for x in boxes)

        merged = True
        while merged and len(bands) > 1:
            merged = False
            for i, a in enumerate(bands):
                for b in bands[i + 1:]:
                    (at, ab), (bt, bb) = extent(a), extent(b)
                    overlap = min(ab, bb) - max(at, bt)
                    if overlap > 0.5 * max(1.0, min(ab - at, bb - bt)):
                        a["strokes"].extend(b["strokes"])
                        a["top"], a["bottom"] = min(at, bt), max(ab, bb)
                        bands.remove(b)
                        merged = True
                        break
                if merged:
                    break
        bands.sort(key=lambda b: extent(b)[0])
        return [sorted(b["strokes"], key=lambda s: s.bbox()[0]) for b in bands]

    # ---- rendering ------------------------------------------------------------
    def render(self, strokes: list[Stroke] | None = None, pad: int = 16,
               target_height: int | None = None) -> Image.Image:
        """Render strokes black-on-white, cropped to their bounding box.

        Used to hand the writing to a recognizer. ``target_height`` scales the
        result, which line recognizers like.
        """
        strokes = self.strokes if strokes is None else strokes
        if not strokes:
            return Image.new("L", (2 * pad, 2 * pad), 255)
        boxes = [s.bbox() for s in strokes]
        x0 = min(b[0] for b in boxes) - pad
        y0 = min(b[1] for b in boxes) - pad
        x1 = max(b[2] for b in boxes) + pad
        y1 = max(b[3] for b in boxes) + pad
        scale = 1.0
        if target_height:
            scale = target_height / max(1.0, (y1 - y0))
        w = max(1, int((x1 - x0) * scale))
        h = max(1, int((y1 - y0) * scale))
        img = Image.new("L", (w, h), 255)
        d = ImageDraw.Draw(img)
        for s in strokes:
            draw_stroke(d, s, ox=-x0, oy=-y0, scale=scale)
        return img


def draw_stroke(d: ImageDraw.ImageDraw, s: Stroke, ox: float = 0, oy: float = 0,
                scale: float = 1.0, color: int = 0, base: float = 4.0) -> None:
    pts = s.points
    if len(pts) == 1:
        r = pen_width(pts[0].pressure, base) * scale / 2
        x, y = (pts[0].x + ox) * scale, (pts[0].y + oy) * scale
        d.ellipse([x - r, y - r, x + r, y + r], fill=color)
        return
    for a, b in zip(pts, pts[1:]):
        w = pen_width((a.pressure + b.pressure) / 2, base) * scale
        ax, ay = (a.x + ox) * scale, (a.y + oy) * scale
        bx, by = (b.x + ox) * scale, (b.y + oy) * scale
        d.line([ax, ay, bx, by], fill=color, width=max(1, round(w)))
        r = w / 2
        d.ellipse([bx - r, by - r, bx + r, by + r], fill=color)
