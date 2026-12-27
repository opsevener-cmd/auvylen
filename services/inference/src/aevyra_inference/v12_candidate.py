"""Fixed V1.2 human-only recipe and private, in-memory checkpoint format.

An RBF head contains standardized training embeddings. Treat the encoded
bytes as sensitive derived study material, never as a public model download.
This module performs no filesystem or network I/O.
"""

import hashlib
from dataclasses import dataclass

import numpy as np

from aevyra_inference.native import Array
from aevyra_inference.native_photo_experiment import photo_split
from aevyra_inference.v11_experiment import kernel

VERSION = "clip-b32-q8-v12-human-rbf1-a01-g125-v1"
RECIPE = "clip-b32-q8-vision/rbf-1/0.1"
DIMENSION = 512
MIN_PHOTOS = 60
MAX_PHOTOS = 300
ALPHA = 0.1
GAMMA = 1.0
GAIN = 1.25
MAGIC = b"AUVYLEN-V12-HUMAN-F64-G125-V1\0"


def _valid_features(x: Array) -> bool:
    return bool(
        x.ndim == 2
        and x.shape[1] == DIMENSION
        and np.isfinite(x).all()
        and np.allclose(np.linalg.norm(x, axis=1), 1.0, rtol=1e-8, atol=1e-8)
    )


@dataclass(frozen=True)
class Candidate:
    center: Array
    scale: Array
    support: Array
    gram_columns: Array
    dual: Array
    gram_mean: float
    target_mean: float

    def validate(self) -> None:
        if self.support.ndim != 2:
            raise ValueError("Invalid private V1.2 support matrix")
        n = len(self.support)
        if (
            not MIN_PHOTOS <= n <= MAX_PHOTOS
            or self.center.shape != (DIMENSION,)
            or self.scale.shape != (DIMENSION,)
            or self.support.shape != (n, DIMENSION)
            or self.gram_columns.shape != (n,)
            or self.dual.shape != (n,)
            or not all(
                np.isfinite(values).all()
                for values in (self.center, self.scale, self.support, self.gram_columns, self.dual)
            )
            or not np.isfinite([self.gram_mean, self.target_mean]).all()
            or np.any(self.scale < 0.05)
            or not 1 <= self.target_mean <= 7
        ):
            raise ValueError("Invalid private V1.2 candidate")

    def predict_raw(self, features: Array) -> Array:
        self.validate()
        if not _valid_features(features):
            raise ValueError("Invalid normalized CLIP features")
        cross = kernel((features - self.center) / self.scale, self.support, GAMMA)
        cross = cross - cross.mean(1, keepdims=True) - self.gram_columns + self.gram_mean
        return np.asarray(self.target_mean + GAIN * (cross @ self.dual), dtype=np.float64)

    def predict(self, features: Array) -> Array:
        return np.asarray(np.clip(self.predict_raw(features), 1, 7), dtype=np.float64)


def fit(features: Array, labels_1_to_5: Array, digests: list[str]) -> Candidate:
    n = len(digests)
    if (
        not MIN_PHOTOS <= n <= MAX_PHOTOS
        or not _valid_features(features)
        or len(features) != n
        or labels_1_to_5.shape != (n,)
        or not np.isfinite(labels_1_to_5).all()
        or np.any((labels_1_to_5 < 1) | (labels_1_to_5 > 5))
    ):
        raise ValueError("Invalid development material for the fixed V1.2 recipe")
    photo_split(digests)
    order = sorted(range(n), key=digests.__getitem__)
    x = features[order]
    target = 1 + 1.5 * (labels_1_to_5[order] - 1)
    center = x.mean(0)
    scale = np.maximum(x.std(0), 0.05)
    support = (x - center) / scale
    gram = kernel(support, support, GAMMA)
    columns = gram.mean(0)
    gram_mean = float(gram.mean())
    centered = gram - columns - columns[:, None] + gram_mean
    eigenvalues, vectors = np.linalg.eigh(centered)
    target_mean = float(target.mean())
    dual = vectors @ ((vectors.T @ (target - target_mean)) / (np.maximum(eigenvalues, 0) + ALPHA))
    candidate = Candidate(center, scale, support, columns, dual, gram_mean, target_mean)
    candidate.validate()
    return candidate


def pack(candidate: Candidate) -> bytes:
    """Fixed-order little-endian float64 bytes; no pickle, archive or filesystem."""
    candidate.validate()
    values = np.concatenate(
        [
            candidate.center,
            candidate.scale,
            candidate.support.reshape(-1),
            candidate.gram_columns,
            candidate.dual,
            [candidate.gram_mean, candidate.target_mean],
        ]
    )
    return MAGIC + len(candidate.support).to_bytes(4, "little") + values.astype("<f8").tobytes()


def load(raw: bytes, expected_sha256: str) -> Candidate:
    """Use only with a separately reviewed exact digest and authorized source."""
    if not raw.startswith(MAGIC) or len(raw) < len(MAGIC) + 4:
        raise ValueError("Invalid V1.2 candidate header")
    offset = len(MAGIC) + 4
    n = int.from_bytes(raw[len(MAGIC) : offset], "little")
    count = 2 * DIMENSION + n * DIMENSION + 2 * n + 2
    if (
        not MIN_PHOTOS <= n <= MAX_PHOTOS
        or len(raw) != offset + 8 * count
        or hashlib.sha256(raw).hexdigest() != expected_sha256
    ):
        raise ValueError("Invalid V1.2 candidate size or digest")
    # The immutable byte backing prevents accidental mutation through the loader.
    values = np.frombuffer(raw, dtype="<f8", offset=offset)
    stop = 2 * DIMENSION + n * DIMENSION
    candidate = Candidate(
        values[:DIMENSION],
        values[DIMENSION : 2 * DIMENSION],
        values[2 * DIMENSION : stop].reshape(n, DIMENSION),
        values[stop : stop + n],
        values[stop + n : stop + 2 * n],
        float(values[-2]),
        float(values[-1]),
    )
    candidate.validate()
    return candidate
