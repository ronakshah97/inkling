"""On-device first, cloud when the device isn't sure."""

from __future__ import annotations

import logging

from ..ink import InkPage
from .base import Recognition, RecognitionError, Recognizer

log = logging.getLogger(__name__)


class HybridRecognizer:
    name = "hybrid"

    def __init__(self, local: Recognizer | None, cloud: Recognizer | None,
                 threshold: float = 0.80):
        self.local = local
        self.cloud = cloud
        self.threshold = threshold

    def available(self) -> bool:
        return any(r is not None and r.available() for r in (self.local, self.cloud))

    def recognize(self, page: InkPage) -> Recognition:
        local_result: Recognition | None = None
        if self.local is not None and self.local.available():
            try:
                local_result = self.local.recognize(page)
            except RecognitionError as e:
                log.warning("on-device recognition failed: %s", e)
            if local_result is not None and local_result.confidence >= self.threshold:
                return local_result
        if self.cloud is not None and self.cloud.available():
            try:
                return self.cloud.recognize(page)
            except RecognitionError as e:
                log.warning("cloud recognition failed, using on-device result: %s", e)
        if local_result is not None:
            return local_result
        raise RecognitionError("No handwriting recognizer is available")
