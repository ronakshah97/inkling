import os
from datetime import date, timedelta, timezone

import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

TZ = timezone(timedelta(hours=-7))
TODAY = date(2026, 12, 11)


class FakeClock:
    def __init__(self, t: float = 1000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, s: float) -> None:
        self.t += s


@pytest.fixture
def tz():
    return TZ


@pytest.fixture
def clock():
    return FakeClock()
