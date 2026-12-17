"""UI state shared by the app and the screens."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
from typing import Any


class View(str, Enum):
    MONTH = "month"
    WEEK = "week"
    DAY = "day"
    REVIEW = "review"


class Tool(str, Enum):
    PEN = "pen"
    ERASER = "eraser"


@dataclass(frozen=True)
class Hit:
    rect: tuple[int, int, int, int]
    action: str
    arg: Any = None

    def contains(self, x: float, y: float) -> bool:
        x0, y0, x1, y1 = self.rect
        return x0 <= x < x1 and y0 <= y < y1


@dataclass
class Draft:
    """A recognized (or existing) event being reviewed."""
    day: date
    title: str
    start: datetime
    end: datetime
    all_day: bool
    notes: str = ""
    title_alternates: list[str] = field(default_factory=list)
    uncertain: dict[str, tuple[str, ...]] = field(default_factory=dict)
    engine: str = ""
    editing_id: str | None = None  # set when editing an existing event
    confidence: float = 1.0
    calendar_id: str | None = None


@dataclass
class UIState:
    view: View
    cursor: date            # the day being looked at
    today: date
    tool: Tool = Tool.PEN
    draft: Draft | None = None
    status: str = ""        # e.g. "Synced 9:02 AM"
    busy: str = ""          # e.g. "Converting…" (shown as a banner)
    message: str = ""       # one-line notice, e.g. an error
    back_view: View = View.MONTH  # where "back" from a day goes
