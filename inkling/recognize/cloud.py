"""Cloud handwriting recognition with Claude.

The ink is rendered to a PNG and sent once; only the picture of the writing
leaves the device, and nothing is stored afterwards.

Credentials: set ANTHROPIC_API_KEY on the Pi (or run ``ant auth login``).
"""

from __future__ import annotations

import base64
import io
import logging

from ..ink import InkPage
from .base import LineResult, Recognition, RecognitionError

log = logging.getLogger(__name__)

MODEL = "claude-opus-5-5"

PROMPT = (
    "This image is handwriting someone just wrote on a calendar's day page to add "
    "an event. Transcribe it exactly, one entry per line of writing, top to bottom. "
    "Keep the writer's words, numbers and times as written (for example '3pm', "
    "'10-11:30'); fix nothing and add nothing. For each line give your confidence "
    "from 0 to 1, up to two whole-line alternate readings, and list any individual "
    "words you are unsure of with up to two alternates each. If a line is "
    "unreadable, give your best guess with low confidence."
)

try:  # pydantic only needed with the cloud extra
    from pydantic import BaseModel

    class _Word(BaseModel):
        word: str
        alternates: list[str]

    class _Line(BaseModel):
        text: str
        confidence: float
        alternates: list[str]
        uncertain_words: list[_Word]

    class _Transcript(BaseModel):
        lines: list[_Line]

except ImportError:  # pragma: no cover
    _Transcript = None  # type: ignore[assignment]


class ClaudeRecognizer:
    name = "claude"

    def __init__(self, client=None, model: str = MODEL, timeout: float = 20.0):
        self._client = client
        self.model = model
        self.timeout = timeout

    def _get_client(self):
        if self._client is None:
            try:
                import anthropic
            except ImportError as e:  # pragma: no cover
                raise RecognitionError("Install inkling[cloud] for cloud recognition") from e
            self._client = anthropic.Anthropic(timeout=self.timeout, max_retries=1)
        return self._client

    def available(self) -> bool:
        if _Transcript is None:
            return False
        if self._client is not None:
            return True
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False
        return True

    def recognize(self, page: InkPage) -> Recognition:
        if page.empty:
            return Recognition((), self.name)
        img = page.render(pad=24)
        # Keep the upload small: the writing area is at most ~1500 px wide.
        if img.width > 1600:
            img = img.resize((1600, max(1, int(img.height * 1600 / img.width))))
        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        data = base64.standard_b64encode(buf.getvalue()).decode("ascii")

        client = self._get_client()
        try:
            import anthropic

            api_errors: tuple[type[BaseException], ...] = (anthropic.APIError,)
        except ImportError:  # pragma: no cover - fake clients in tests
            api_errors = ()
        try:
            resp = client.beta.messages.parse(
                model=self.model,
                max_tokens=2048,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                output_config={"effort": "low"},
                output_format=_Transcript,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}},
                        {"type": "text", "text": PROMPT},
                    ],
                }],
            )
        except api_errors as e:
            raise RecognitionError(f"Cloud recognition failed: {e}") from e
        except Exception as e:  # no credentials, network trouble, SDK errors
            raise RecognitionError(f"Cloud recognition unavailable: {e}") from e

        if getattr(resp, "stop_reason", None) == "refusal":
            raise RecognitionError("Cloud recognizer declined the request")
        parsed = getattr(resp, "parsed_output", None)
        if parsed is None:
            raise RecognitionError("Cloud recognizer returned no transcript")
        lines = tuple(
            LineResult(
                text=l.text.strip(),
                confidence=max(0.0, min(1.0, l.confidence)),
                alternates=tuple(a for a in l.alternates[:2] if a and a != l.text),
                uncertain_words={w.word: tuple(w.alternates[:2]) for w in l.uncertain_words},
            )
            for l in parsed.lines
            if l.text.strip()
        )
        return Recognition(lines, self.name)
