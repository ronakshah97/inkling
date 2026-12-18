"""Settings, read from ~/.config/inkling/config.toml (all optional)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from zoneinfo import ZoneInfo

CONFIG_DIR = Path(os.environ.get("INKLING_HOME", Path.home() / ".config" / "inkling"))

EXAMPLE = """\
# Inkling settings. Every line is optional.

# Screen (ED103TC2 10.3" panel)
width = 1872
height = 1404

# "sunday" or "monday"
week_start = "sunday"
# IANA timezone, e.g. "America/Denver". Empty = the Pi's timezone.
timezone = ""

# Seconds without the pen touching before writing converts on its own (0 = off)
auto_convert_seconds = 1.5
# Length of an event when only a start time is written (0 = no length: it
# shows as just "3:00 PM"; tap Longer on the review screen to give it one)
default_event_minutes = 0

# Handwriting recognition: "hybrid" (on-device first, cloud when unsure),
# "local", "cloud", or "demo" (simulator only; asks for text in the terminal)
recognizer = "hybrid"
# Below this confidence the on-device result is double-checked in the cloud
cloud_threshold = 0.80

# Google Calendar sync
sync_minutes = 5

# Full-screen refresh after this many partial refreshes (clears ghosting)
full_refresh_every = 12
"""


@dataclass
class Settings:
    width: int = 1872
    height: int = 1404
    week_start: str = "sunday"
    timezone: str = ""
    auto_convert_seconds: float = 1.5
    default_event_minutes: int = 0
    recognizer: str = "hybrid"
    cloud_threshold: float = 0.80
    sync_minutes: float = 5
    full_refresh_every: int = 12
    data_dir: Path = field(default_factory=lambda: CONFIG_DIR)

    @property
    def week_start_index(self) -> int:
        return 6 if self.week_start.lower().startswith("sun") else 0

    @property
    def tz(self):
        if self.timezone:
            return ZoneInfo(self.timezone)
        return _local_tz()

    @property
    def db_path(self) -> Path:
        return self.data_dir / "inkling.db"

    @property
    def google_token_path(self) -> Path:
        return self.data_dir / "google-token.json"

    @property
    def google_client_path(self) -> Path:
        return self.data_dir / "google-client.json"

    @property
    def calibration_path(self) -> Path:
        return self.data_dir / "pen-calibration.json"

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        path = path or (CONFIG_DIR / "config.toml")
        s = cls()
        if path.exists():
            data = tomllib.loads(path.read_text())
            names = {f.name for f in fields(cls)}
            for k, v in data.items():
                if k in names and k != "data_dir":
                    setattr(s, k, type(getattr(s, k))(v))
        return s


def _local_tz():
    try:
        link = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in link:
            return ZoneInfo(link.split("zoneinfo/", 1)[1])
    except Exception:
        pass
    from datetime import datetime

    return datetime.now().astimezone().tzinfo
