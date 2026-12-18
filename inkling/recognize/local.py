"""On-device handwriting recognition with TrOCR.

Uses Microsoft's ``trocr-small-handwritten`` model (MIT licensed) through
Hugging Face ``transformers``. Each line of writing is rendered to an image and
read separately; beam search gives alternates, and the best beam's average
log-probability becomes the confidence the hybrid recognizer compares against
its threshold.

Install on the Pi with ``pip install inkling[local]``. The first run downloads
the model (~250 MB) into the Hugging Face cache; after that it works offline.
"""

from __future__ import annotations

import logging
import math
import threading

from ..ink import InkPage
from .base import LineResult, Recognition, RecognitionError
from .tidy import tidy_line

log = logging.getLogger(__name__)

DEFAULT_MODEL = "microsoft/trocr-small-handwritten"
# Confidence given to a line whose time still looks wrong after tidying, so the
# hybrid recognizer sends it to the cloud.
SUSPICIOUS_CONFIDENCE = 0.5


class TrOCRRecognizer:
    name = "trocr"

    def __init__(self, model_name: str = DEFAULT_MODEL, num_beams: int = 4,
                 line_height: int = 96, backend=None):
        self.model_name = model_name
        self.num_beams = num_beams
        self.line_height = line_height
        self._backend = backend  # (processor, model) for tests
        self._lock = threading.Lock()

    def available(self) -> bool:
        if self._backend is not None:
            return True
        try:
            import torch  # noqa: F401
            import transformers  # noqa: F401
        except ImportError:
            return False
        return True

    def warm_up(self) -> None:
        """Load the model ahead of the first conversion (takes several seconds)."""
        self._load()

    def _load(self):
        with self._lock:
            if self._backend is None:
                try:
                    from transformers import TrOCRProcessor, VisionEncoderDecoderModel
                except ImportError as e:
                    raise RecognitionError("Install inkling[local] for on-device recognition") from e
                log.info("loading %s", self.model_name)
                # The model loads fine, but transformers prints a weights report
                # (an unused pooler layer listed as MISSING) and a progress bar.
                from transformers.utils import logging as hf_logging

                hf_logging.set_verbosity_error()
                hf_logging.disable_progress_bar()
                processor = TrOCRProcessor.from_pretrained(self.model_name)
                model = VisionEncoderDecoderModel.from_pretrained(self.model_name)
                model.eval()
                self._backend = (processor, model)
            return self._backend

    def recognize(self, page: InkPage) -> Recognition:
        if page.empty:
            return Recognition((), self.name)
        processor, model = self._load()
        results = []
        for strokes in page.lines():
            img = page.render(strokes, pad=12, target_height=self.line_height).convert("RGB")
            try:
                results.append(self._read_line(processor, model, img))
            except Exception as e:  # model/runtime errors
                raise RecognitionError(f"On-device recognition failed: {e}") from e
        return Recognition(tuple(r for r in results if r.text), self.name)

    def _read_line(self, processor, model, img) -> LineResult:
        import torch

        pixel_values = processor(images=img, return_tensors="pt").pixel_values
        n = max(1, min(3, self.num_beams))
        with torch.no_grad():
            out = model.generate(
                pixel_values,
                num_beams=self.num_beams,
                num_return_sequences=n,
                max_new_tokens=48,
                output_scores=True,
                return_dict_in_generate=True,
            )
        texts = [t.strip() for t in processor.batch_decode(out.sequences, skip_special_tokens=True)]
        scores = getattr(out, "sequences_scores", None)
        conf = math.exp(float(scores[0])) if scores is not None else 0.5
        best, suspicious = tidy_line(texts[0]) if texts else ("", False)
        if suspicious:
            conf = min(conf, SUSPICIOUS_CONFIDENCE)
        alternates = []
        for t in texts[1:]:
            t = tidy_line(t)[0] if t else t
            if t and t != best and t not in alternates:
                alternates.append(t)
        return LineResult(best, max(0.0, min(1.0, conf)), tuple(alternates[:2]))
