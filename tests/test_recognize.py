import pytest

from inkling.ink import InkPage, Point
from inkling.recognize.base import LineResult, Recognition, RecognitionError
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


def test_trocr_tidies_and_flags_doubtful_times():
    torch = pytest.importorskip("torch")

    class Proc:
        def __call__(self, images, return_tensors):
            class R:
                pixel_values = torch.zeros(1, 3, 4, 4)
            return R()

        def batch_decode(self, seqs, skip_special_tokens):
            return ["Flight to Denver bam .", "Flight to Denver 6am .", "Flight to Denver 8am"]

    class Model:
        def generate(self, pixel_values, **kw):
            class Out:
                sequences = [1, 2, 3]
                sequences_scores = torch.tensor([-0.02, -0.9, -1.2])
            return Out()

    line = TrOCRRecognizer(backend=(Proc(), Model())).recognize(page()).lines[0]
    assert line.text == "Flight to Denver 6am"
    assert line.alternates == ("Flight to Denver 8am",)
    assert line.confidence <= 0.5  # so the hybrid recognizer asks the cloud


# ---- The real model, when it has been downloaded -----------------------------
def _model_cached() -> bool:
    try:
        from huggingface_hub import try_to_load_from_cache
    except ImportError:
        return False
    hit = try_to_load_from_cache("microsoft/trocr-small-handwritten", "config.json")
    return isinstance(hit, str)


def font_ink(lines, size=70, x0=300, y0=300, gap=40):
    """Turn typed text into pen strokes (one vertical stroke per run of dark pixels)."""
    from PIL import Image, ImageDraw, ImageFont
    from importlib.resources import files
    from inkling.ink import Point

    font_path = next(p for p in files("inkling.assets.fonts").iterdir() if p.name.endswith(".ttf"))
    font = ImageFont.truetype(str(font_path), size)
    page = InkPage()
    y = y0
    for text in lines:
        l, t, r, b = font.getbbox(text)
        img = Image.new("L", (r - l + 4, b - t + 4), 255)
        ImageDraw.Draw(img).text((2 - l, 2 - t), text, font=font, fill=0)
        px = img.load()
        for col in range(0, img.width, 2):
            row = 0
            while row < img.height:
                if px[col, row] < 128:
                    start = row
                    while row < img.height and px[col, row] < 128:
                        row += 1
                    page.pen_down(Point(x0 + col, y + start))
                    page.pen_up(Point(x0 + col, y + row))
                row += 1
        y += img.height + gap
    return page


@pytest.mark.skipif(not _model_cached(), reason="TrOCR model not downloaded")
def test_real_trocr_reads_two_lines_end_to_end():
    pytest.importorskip("torch")
    p = font_ink(["Dentist 3pm", "Bring forms"])
    assert len(p.lines()) == 2
    r = TrOCRRecognizer().recognize(p)
    assert [l.text for l in r.lines] == ["Dentist 3pm", "Bring forms"]
    assert all(0.0 < l.confidence <= 1.0 for l in r.lines)
