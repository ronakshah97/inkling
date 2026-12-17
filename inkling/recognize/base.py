"""Handwriting recognition interfaces."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from ..ink import InkPage


class RecognitionError(RuntimeError):
    pass


@dataclass(frozen=True)
class LineResult:
    text: str
    confidence: float  # 0..1
    alternates: tuple[str, ...] = ()
    # Words the recognizer was unsure of, with their alternates.
    uncertain_words: dict[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class Recognition:
    lines: tuple[LineResult, ...]
    engine: str

    @property
    def text(self) -> str:
        return "\n".join(l.text for l in self.lines if l.text)

    @property
    def confidence(self) -> float:
        return min((l.confidence for l in self.lines), default=0.0)


class Recognizer(Protocol):
    name: str

    def recognize(self, page: InkPage) -> Recognition: ...

    def available(self) -> bool: ...
