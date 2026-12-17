import json

import httpx2 as httpx
import pytest

from inkling.ink import InkPage, Point
from inkling.recognize.base import LineResult, Recognition, RecognitionError
from inkling.recognize.cloud import ClaudeRecognizer
from inkling.recognize.fake import ScriptedRecognizer
from inkling.recognize.hybrid import HybridRecognizer
from inkling.recognize.local import TrOCRRecognizer


def page():
    p = InkPage()
    p.pen_down(Point(10, 10, 0.5, 0))
    p.pen_move(Point(100, 40, 0.5, 0.1))
    p.pen_up(None)
    return p


class Fixed:
    def __init__(self, text, conf, name="x", fail=False):
        self.name, self.text, self.conf, self.fail = name, text, conf, fail
        self.calls = 0

    def available(self):
        return True

    def recognize(self, page):
        self.calls += 1
        if self.fail:
            raise RecognitionError("down")
        return Recognition((LineResult(self.text, self.conf),), self.name)


def test_hybrid_uses_local_when_confident():
    local, cloud = Fixed("a", 0.95, "local"), Fixed("b", 0.99, "cloud")
    r = HybridRecognizer(local, cloud, 0.8).recognize(page())
    assert r.engine == "local" and cloud.calls == 0


def test_hybrid_asks_cloud_when_unsure():
    local, cloud = Fixed("a", 0.4, "local"), Fixed("b", 0.99, "cloud")
    assert HybridRecognizer(local, cloud, 0.8).recognize(page()).engine == "cloud"


def test_hybrid_falls_back_to_local_when_cloud_fails():
    local, cloud = Fixed("a", 0.4, "local"), Fixed("b", 0.99, "cloud", fail=True)
    assert HybridRecognizer(local, cloud, 0.8).recognize(page()).engine == "local"


def test_hybrid_cloud_only_and_nothing():
    assert HybridRecognizer(None, Fixed("b", 0.9, "cloud")).recognize(page()).engine == "cloud"
    with pytest.raises(RecognitionError):
        HybridRecognizer(None, Fixed("b", 0.9, "cloud", fail=True)).recognize(page())


def test_scripted():
    r = ScriptedRecognizer(["a\nb"]).recognize(page())
    assert r.text == "a\nb" and len(r.lines) == 2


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


# ---- TrOCR recognizer with a stand-in model ---------------------------------
def test_trocr_reads_each_line_with_alternates():
    torch = pytest.importorskip("torch")

    class Proc:
        def __call__(self, images, return_tensors):
            class R:
                pixel_values = torch.zeros(1, 3, 4, 4)
            return R()

        def batch_decode(self, seqs, skip_special_tokens):
            return ["Dentist 3pm", "Dentists 3pm", "Dentist 3pm"]

    class Model:
        def generate(self, pixel_values, **kw):
            class Out:
                sequences = [1, 2, 3]
                sequences_scores = torch.tensor([-0.05, -0.9, -1.2])
            return Out()

    p = page()
    r = TrOCRRecognizer(backend=(Proc(), Model())).recognize(p)
    assert r.text == "Dentist 3pm"
    assert r.lines[0].alternates == ("Dentists 3pm",)
    assert 0.9 < r.lines[0].confidence <= 1.0
