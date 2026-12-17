"""Simulator stand-in: you type what you wrote, in the terminal.

Lets the whole flow be tried on a laptop with no recognition model and no
cloud account.
"""

from __future__ import annotations

from ..ink import InkPage
from .base import LineResult, Recognition


class ConsoleRecognizer:
    name = "console"

    def available(self) -> bool:
        return True

    def recognize(self, page: InkPage) -> Recognition:
        print("\n[inkling] What did you write? (blank line to finish)")
        lines = []
        while True:
            try:
                ln = input("> ")
            except EOFError:
                break
            if not ln.strip():
                break
            lines.append(ln.strip())
        return Recognition(tuple(LineResult(l, 1.0) for l in lines), self.name)
