"""A scripted recognizer for tests and the simulator's demo mode."""

from __future__ import annotations

from collections import deque

from ..ink import InkPage
from .base import LineResult, Recognition


class ScriptedRecognizer:
    """Returns queued answers in order; useful in tests and demos.

    Each answer is a text string (one line per ``\\n``) or a ready Recognition.
    """

    name = "scripted"

    def __init__(self, answers=(), confidence: float = 0.95):
        self.answers = deque(answers)
        self.confidence = confidence
        self.calls = 0

    def available(self) -> bool:
        return True

    def recognize(self, page: InkPage) -> Recognition:
        self.calls += 1
        a = self.answers.popleft() if self.answers else "New event"
        if isinstance(a, Recognition):
            return a
        lines = tuple(LineResult(t, self.confidence) for t in a.splitlines())
        return Recognition(lines, self.name)
