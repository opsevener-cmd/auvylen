"""Single-photo raw inference for the reviewed G125 recipe. No storage or cache."""

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from aevyra_inference.native import Array
from aevyra_inference.v11_candidate import DIMENSION, GAIN_VERSION, Candidate


@dataclass(frozen=True)
class GainPredictor:
    """Use only within a live authorized operation. The caller clamps once."""

    embedding: Callable[[bytes], Array]
    old_predict: Callable[[Array], float]
    candidate: Candidate
    check_live: Callable[[], None]

    def predict(self, payload: bytes) -> float:
        if self.candidate.version != GAIN_VERSION:
            raise ValueError("Expected the G125 candidate")
        self.check_live()
        vector = np.asarray(self.embedding(payload), dtype=np.float64)
        norm = float(np.linalg.norm(vector))
        if vector.shape != (DIMENSION,) or not math.isfinite(norm) or norm <= 0:
            raise ValueError("Invalid CLIP embedding")
        old = np.asarray([self.old_predict(vector)], dtype=np.float64)
        raw = float(self.candidate.predict_raw((vector / norm)[None, :], old)[0])
        if not math.isfinite(raw):
            raise ValueError("Invalid G125 result")
        self.check_live()
        return raw
