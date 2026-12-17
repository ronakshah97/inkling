"""Map pen-tablet coordinates to screen pixels.

The pen sensor sits behind the panel and is larger than it, so a raw tablet
reading has to be mapped onto the screen. We fit an affine transform
(scale, rotation, skew, offset) to calibration taps by least squares; four
corner taps are enough, more taps average out the error.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


def _solve3(a: list[list[float]], b: list[float]) -> list[float]:
    """Solve a 3x3 linear system with Gaussian elimination."""
    m = [row[:] + [bv] for row, bv in zip(a, b)]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            raise ValueError("calibration points are degenerate (all in a line?)")
        m[col], m[piv] = m[piv], m[col]
        for r in range(3):
            if r != col:
                f = m[r][col] / m[col][col]
                for c in range(col, 4):
                    m[r][c] -= f * m[col][c]
    return [m[i][3] / m[i][i] for i in range(3)]


@dataclass(frozen=True)
class Calibration:
    # screen_x = a*tx + b*ty + c ; screen_y = d*tx + e*ty + f
    a: float = 1.0
    b: float = 0.0
    c: float = 0.0
    d: float = 0.0
    e: float = 1.0
    f: float = 0.0

    def map(self, tx: float, ty: float) -> tuple[float, float]:
        return (self.a * tx + self.b * ty + self.c, self.d * tx + self.e * ty + self.f)

    @classmethod
    def fit(cls, tablet_pts: list[tuple[float, float]],
            screen_pts: list[tuple[float, float]]) -> "Calibration":
        if len(tablet_pts) != len(screen_pts) or len(tablet_pts) < 3:
            raise ValueError("need at least 3 matching points")
        # Normal equations: (A^T A) p = A^T y with rows [tx, ty, 1].
        ata = [[0.0] * 3 for _ in range(3)]
        atx = [0.0] * 3
        aty = [0.0] * 3
        for (tx, ty), (sx, sy) in zip(tablet_pts, screen_pts):
            row = (tx, ty, 1.0)
            for i in range(3):
                for j in range(3):
                    ata[i][j] += row[i] * row[j]
                atx[i] += row[i] * sx
                aty[i] += row[i] * sy
        a, b, c = _solve3(ata, atx)
        d, e, f = _solve3(ata, aty)
        return cls(a, b, c, d, e, f)

    @classmethod
    def centered(cls, tablet_max: tuple[int, int], tablet_mm: tuple[float, float],
                 panel_mm: tuple[float, float], screen_px: tuple[int, int],
                 flip_x: bool = False, flip_y: bool = False) -> "Calibration":
        """A starting guess: the panel sits in the middle of the sensor."""
        ux = tablet_max[0] / tablet_mm[0]  # tablet units per mm
        uy = tablet_max[1] / tablet_mm[1]
        ox = (tablet_mm[0] - panel_mm[0]) / 2 * ux
        oy = (tablet_mm[1] - panel_mm[1]) / 2 * uy
        sx = screen_px[0] / (panel_mm[0] * ux)
        sy = screen_px[1] / (panel_mm[1] * uy)
        a, c = (sx, -ox * sx) if not flip_x else (-sx, screen_px[0] + ox * sx)
        e, f = (sy, -oy * sy) if not flip_y else (-sy, screen_px[1] + oy * sy)
        return cls(a, 0.0, c, 0.0, e, f)

    def save(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(self.__dict__, indent=2))

    @classmethod
    def load(cls, path: str | Path) -> "Calibration":
        return cls(**json.loads(Path(path).read_text()))


# Huion Inspiroy 2 L active area and the ED103TC2 panel's active area.
HUION_INSPIROY_2L_MM = (266.7, 166.7)
ED103TC2_MM = (209.66, 157.25)
