"""Fonts, sizes and drawing helpers for a 16-gray E-ink panel.

Layouts were designed at 1200x900 and are scaled to the panel with ``u()``.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

from PIL import Image, ImageDraw, ImageFont

BLACK = 0
WHITE = 255
GRAY = 0x99       # rule lines, secondary text on white (16-gray step)
DARK_GRAY = 0x55  # helper text
LIGHT = 0xDD      # light fills


class S:
    """The "Paper planner" look: serif type, thin gray rules, dark-gray accents."""
    radius_k = 0.5      # corner radius multiplier
    outline_w = 1.2     # box outline width (design px)
    grid = GRAY         # calendar grid lines
    grid_w = 1
    rule = 1.5          # line under the header
    rule2 = 1           # line under weekday names / day headers
    bar = DARK_GRAY     # multi-day bars
    bar_text = WHITE
    primary = 0x33      # filled buttons and the active toggle
    accent = DARK_GRAY  # mark beside events in lists


REGULAR = "IBMPlexSerif-Regular.ttf"
BOLD = "IBMPlexSerif-SemiBold.ttf"
DISPLAY = "DMSerifDisplay-Regular.ttf"   # titles and big numbers
DISPLAY_MIN = 44                          # bold sizes from here up use DISPLAY
DISPLAY_SCALE = 1.12
TEXT_SCALE = 0.98


@dataclass(frozen=True)
class Scale:
    width: int = 1872
    height: int = 1404
    design_width: int = 1200

    @property
    def s(self) -> float:
        return self.width / self.design_width

    def u(self, v: float) -> int:
        return round(v * self.s)


def _font_path(name: str) -> str:
    return str(resources.files("inkling") / "assets" / "fonts" / name)


@lru_cache(maxsize=128)
def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    if bold and size >= DISPLAY_MIN:
        return ImageFont.truetype(_font_path(DISPLAY), max(1, round(size * DISPLAY_SCALE)))
    return ImageFont.truetype(_font_path(BOLD if bold else REGULAR), max(1, round(size * TEXT_SCALE)))


def text_width(f: ImageFont.FreeTypeFont, s: str) -> float:
    return f.getlength(s)


def ellipsize(f: ImageFont.FreeTypeFont, s: str, max_w: float) -> str:
    if text_width(f, s) <= max_w:
        return s
    while s and text_width(f, s + "…") > max_w:
        s = s[:-1]
    return (s.rstrip() + "…") if s else "…"


def wrap(f: ImageFont.FreeTypeFont, s: str, max_w: float, max_lines: int) -> list[str]:
    words = s.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if text_width(f, trial) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
        if len(lines) == max_lines:
            break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    used = " ".join(lines)
    if len(used) < len(" ".join(words)) and lines:
        lines[-1] = ellipsize(f, lines[-1] + " …", max_w) if not lines[-1].endswith("…") else lines[-1]
    return [ellipsize(f, ln, max_w) for ln in lines]


def chevron(d: ImageDraw.ImageDraw, cx: int, cy: int, size: int, left: bool,
            color: int = BLACK, width: int = 5) -> None:
    h = size // 2
    if left:
        pts = [(cx + h // 2, cy - h), (cx - h // 2, cy), (cx + h // 2, cy + h)]
    else:
        pts = [(cx - h // 2, cy - h), (cx + h // 2, cy), (cx - h // 2, cy + h)]
    d.line(pts, fill=color, width=width, joint="curve")


def pen_icon(d: ImageDraw.ImageDraw, x: int, y: int, size: int, color: int) -> None:
    s = size
    body = [(x + 0.12 * s, y + 0.88 * s), (x + 0.27 * s, y + 0.83 * s), (x + 0.8 * s, y + 0.3 * s),
            (x + 0.7 * s, y + 0.2 * s), (x + 0.17 * s, y + 0.73 * s)]
    d.polygon(body, outline=color, width=max(2, s // 12))


def new_canvas(sc: Scale) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("L", (sc.width, sc.height), WHITE)
    return img, ImageDraw.Draw(img)
