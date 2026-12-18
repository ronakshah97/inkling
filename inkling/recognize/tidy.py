"""Clean up what the handwriting model read, and flag lines worth a second look.

TrOCR was trained on scanned essays, so it often adds a trailing " ." and it
mixes up look-alike characters inside times ("12-lpm", "bam" for "6am").
``tidy_line`` fixes the common cases and reports when a line still has a time
that doesn't make sense, so the hybrid recognizer can ask the cloud instead.
"""

from __future__ import annotations

import re

from ..timeparse import RANGE_RE, SINGLE_RE

# Letters the model confuses with digits inside a time.
_LOOKALIKE = str.maketrans({"l": "1", "I": "1", "|": "1", "o": "0", "O": "0",
                            "s": "5", "S": "5", "b": "6", "B": "8", "z": "2", "Z": "2"})

# A time-like token that contains at least one digit: "1lam", "l2:3o", "5pm".
_MIXED_TIME = re.compile(r"(?<![\w:])([0-9lIoOsSbBzZ|]{1,2}(?::[0-9oO]{2})?)(am|pm|a|p)\b")
# Letters only, lowercase, glued to am/pm: "lpm", "bam", "spm".
_LETTER_TIME = re.compile(r"(?<![\w:])([losbz]{1,2})(am|pm)\b")
# Anything that looks like it was meant as a clock time.
_CLOCKISH = re.compile(r"\S*\d\S*\s*(?:am|pm)\b|\d+\s*:\s*\d\S*|\d+\.\d\b", re.IGNORECASE)


def _fix_time(m: re.Match) -> str:
    digits, suffix = m.group(1), m.group(2)
    return digits.translate(_LOOKALIKE) + suffix


def tidy_line(text: str) -> tuple[str, bool]:
    """Return (cleaned text, suspicious)."""
    original = text
    t = " ".join(text.split())
    t = re.sub(r"\s+[.,]$", "", t)              # trailing " ."
    t = re.sub(r"\s*:\s*", ":", t) if re.search(r"\d\s*:\s*\d", t) else t
    t = re.sub(r"(\d)\s*([ap]m)\b", r"\1\2", t, flags=re.IGNORECASE)
    suspicious = bool(re.search(r"[()\[\]{}]", t))
    t = re.sub(r"\s*[()\[\]{}]\s*", " ", t).strip()

    def mixed(m: re.Match) -> str:
        return _fix_time(m) if any(c.isdigit() for c in m.group(1)) else m.group(0)

    fixed = _MIXED_TIME.sub(mixed, t)
    fixed = _LETTER_TIME.sub(_fix_time, fixed)
    if fixed != t:
        suspicious = True  # we guessed; let the cloud confirm when it can
        t = fixed

    covered = [m.span() for r in (RANGE_RE, SINGLE_RE) for m in r.finditer(t)]
    for m in _CLOCKISH.finditer(t):
        a, b = m.span()
        if not any(s <= a and b <= e for s, e in covered):
            suspicious = True
            break
    return (t if t else original.strip()), suspicious
