"""Input events in screen pixel coordinates."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class PenPhase(str, Enum):
    DOWN = "down"
    MOVE = "move"
    UP = "up"
    HOVER = "hover"   # pen near the screen but not touching
    AWAY = "away"     # pen left proximity


@dataclass(frozen=True)
class PenEvent:
    phase: PenPhase
    x: float
    y: float
    pressure: float
    t: float
    eraser: bool = False  # pen flipped / side button held


@dataclass(frozen=True)
class Tap:
    """A finger tap, or a short pen tap outside a writing area."""
    x: float
    y: float
    t: float


@dataclass(frozen=True)
class Swipe:
    dx: float  # positive = finger moved right
    dy: float
    t: float


@dataclass(frozen=True)
class Quit:
    t: float = 0.0


InputEvent = PenEvent | Tap | Swipe | Quit
