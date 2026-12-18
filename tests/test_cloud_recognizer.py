"""Claude cloud recognizer against a mocked API (needs the cloud extra)."""
import json

import pytest

httpx = pytest.importorskip("httpx2")
pytest.importorskip("anthropic")

from inkling.ink import InkPage  # noqa: E402
from inkling.recognize.base import RecognitionError  # noqa: E402
from inkling.recognize.cloud import ClaudeRecognizer  # noqa: E402

from .test_recognize import page  # noqa: E402


# ---- Claude recognizer against a mocked HTTP API ---------------------------
def _client(handler):
    import anthropic

    return anthropic.Anthropic(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(handler)),
                               max_retries=0)


def _message(payload: dict, stop="end_turn"):
    return {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
        "content": [{"type": "text", "text": json.dumps(payload)}],
        "stop_reason": stop, "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 10},
    }


def test_claude_recognizer_request_and_parse():
    seen = {}

    def handler(req: httpx.Request):
        seen["body"] = json.loads(req.content)
        seen["beta"] = req.headers.get("anthropic-beta")
        return httpx.Response(200, json=_message({"lines": [
            {"text": "Dentist 3pm", "confidence": 0.93, "alternates": ["Dentists 3pm"], "uncertain_words": []},
            {"text": "bring insurance card", "confidence": 0.7, "alternates": [],
             "uncertain_words": [{"word": "insurance", "alternates": ["insurer"]}]},
        ]}))

    r = ClaudeRecognizer(client=_client(handler)).recognize(page())
    assert r.text == "Dentist 3pm\nbring insurance card"
    assert r.lines[0].alternates == ("Dentists 3pm",)
    assert r.lines[1].uncertain_words == {"insurance": ("insurer",)}
    assert r.confidence == 0.7
    body = seen["body"]
    assert body["model"] == "claude-opus-5-5"
    assert body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in seen["beta"]
    img = body["messages"][0]["content"][0]
    assert img["type"] == "image" and img["source"]["media_type"] == "image/png"
    assert body["output_config"]["format"]["type"] == "json_schema"


def test_claude_recognizer_refusal_and_http_errors():
    r = ClaudeRecognizer(client=_client(lambda req: httpx.Response(200, json=_message({"lines": []}, "refusal"))))
    with pytest.raises(RecognitionError):
        r.recognize(page())
    r = ClaudeRecognizer(client=_client(lambda req: httpx.Response(500, json={"type": "error", "error": {"type": "api_error", "message": "boom"}})))
    with pytest.raises(RecognitionError):
        r.recognize(page())


def test_claude_recognizer_empty_page_makes_no_call():
    def handler(req):
        raise AssertionError("should not be called")

    assert ClaudeRecognizer(client=_client(handler)).recognize(InkPage()).lines == ()


