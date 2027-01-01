"""V1.2 predictor for a caller with an already-authorized, digest-verified head.

The caller owns artifact access and release policy. This module has no consumer
registration, storage access or dependency on the holdout evaluator.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from aevyra_inference import v12_candidate
from aevyra_inference.native import Array


@dataclass(frozen=True)
class V12Predictor:
    embedding: Callable[[bytes], Array]
    head: v12_candidate.Candidate

    def predict_batch(self, payloads: Sequence[bytes]) -> Array:
        if not payloads:
            raise ValueError("At least one input is required")
        rows = []
        for payload in payloads:
            vector = np.asarray(self.embedding(payload), dtype=np.float64)
            if vector.shape != (v12_candidate.DIMENSION,):
                raise ValueError("Invalid CLIP embedding dimensions")
            norm = np.linalg.norm(vector)
            if not np.isfinite(norm) or norm <= 0:
                raise ValueError("Invalid CLIP embedding norm")
            rows.append(vector / norm)
        return self.head.predict(np.stack(rows))

    def predict(self, payload: bytes) -> float:
        return float(self.predict_batch([payload])[0])
