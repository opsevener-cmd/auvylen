"""Fixed V1.1 blend recipe and private, in-memory checkpoint format.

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

VERSION = "clip-b32-q8-v11-blend-rbf1-a01-v1"
GAIN_VERSION = "clip-b32-q8-v11-blend-rbf1-a01-g125-v1"
RECIPE = "clip-b32-q8-ridge-all197-v1/rbf-1/0.1"
DIMENSION = 512
MIN_PHOTOS = 60
MAX_PHOTOS = 300
ALPHA = 0.1
GAMMA = 1.0
BLEND_WEIGHT = 0.5
MAGIC = b"AUVYLEN-V11-BLEND-F64-V1\0"
GAIN_MAGIC = b"AUVYLEN-V11-BLEND-F64-G125-V1\0"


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
    v1_center: float
    v1_slope: float
    gain_125: bool = False

    @property
    def version(self) -> str:
        return GAIN_VERSION if self.gain_125 else VERSION

    @property
    def gain(self) -> float:
        return 1.25 if self.gain_125 else 1.0

    def validate(self) -> None:
        if not isinstance(self.gain_125, bool) or self.support.ndim != 2:
            raise ValueError("Invalid private V1.1 support matrix")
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
            or not np.isfinite(
                [self.gram_mean, self.target_mean, self.v1_center, self.v1_slope]
            ).all()
            or np.any(self.scale < 0.05)
            or not 1 <= self.target_mean <= 7
            or self.v1_slope < 0
        ):
            raise ValueError("Invalid private V1.1 candidate")

    def predict_raw(self, features: Array, v1_raw: Array) -> Array:
        self.validate()
        if (
            not _valid_features(features)
            or v1_raw.shape != (len(features),)
            or not np.isfinite(v1_raw).all()
        ):
            raise ValueError("Invalid normalized CLIP features or V1 scores")
        cross = kernel((features - self.center) / self.scale, self.support, GAMMA)
        cross = cross - cross.mean(1, keepdims=True) - self.gram_columns + self.gram_mean
        new = cross @ self.dual + self.target_mean
        calibrated = self.target_mean + self.v1_slope * (v1_raw - self.v1_center)
        blend = BLEND_WEIGHT * calibrated + (1 - BLEND_WEIGHT) * new
        if self.gain_125:
            blend = self.target_mean + self.gain * (blend - self.target_mean)
        return np.asarray(blend, dtype=np.float64)

    def predict(self, features: Array, v1_raw: Array) -> Array:
        return np.asarray(np.clip(self.predict_raw(features, v1_raw), 1, 7), dtype=np.float64)


def fit(features: Array, labels_1_to_5: Array, v1_raw: Array, digests: list[str]) -> Candidate:
    """Fit the frozen recipe on the reviewed development roster, not a holdout."""
    n = len(digests)
    if (
        not MIN_PHOTOS <= n <= MAX_PHOTOS
        or not _valid_features(features)
        or len(features) != n
        or labels_1_to_5.shape != (n,)
        or v1_raw.shape != (n,)
        or not np.isfinite(labels_1_to_5).all()
        or not np.isfinite(v1_raw).all()
        or np.any((labels_1_to_5 < 1) | (labels_1_to_5 > 5))
    ):
        raise ValueError("Invalid development material for the fixed V1.1 recipe")
    photo_split(digests)
    order = sorted(range(n), key=digests.__getitem__)
    x = features[order]
    target = 1 + 1.5 * (labels_1_to_5[order] - 1)
    raw = v1_raw[order]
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
    v1_center = float(raw.mean())
    centered_raw = raw - v1_center
    variance = float(np.mean(centered_raw**2))
    slope = (
        max(0.0, float(np.mean(centered_raw * (target - target_mean))) / variance)
        if variance > 1e-12
        else 0.0
    )
    candidate = Candidate(
        center, scale, support, columns, dual, gram_mean, target_mean, v1_center, slope
    )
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
            [candidate.gram_mean, candidate.target_mean, candidate.v1_center, candidate.v1_slope],
        ]
    )
    header = GAIN_MAGIC if candidate.gain_125 else MAGIC
    return header + len(candidate.support).to_bytes(4, "little") + values.astype("<f8").tobytes()


def load(raw: bytes, expected_sha256: str, *, expected_version: str | None = None) -> Candidate:
    """Use only with a separately reviewed exact digest and authorized source."""
    header = GAIN_MAGIC if raw.startswith(GAIN_MAGIC) else MAGIC
    if not raw.startswith(header) or len(raw) < len(header) + 4:
        raise ValueError("Invalid V1.1 candidate header")
    offset = len(header) + 4
    n = int.from_bytes(raw[len(header) : offset], "little")
    count = 2 * DIMENSION + n * DIMENSION + 2 * n + 4
    if (
        not MIN_PHOTOS <= n <= MAX_PHOTOS
        or len(raw) != offset + 8 * count
        or hashlib.sha256(raw).hexdigest() != expected_sha256
    ):
        raise ValueError("Invalid V1.1 candidate size or digest")
    # The immutable byte backing prevents accidental mutation through the loader.
    values = np.frombuffer(raw, dtype="<f8", offset=offset)
    stop = 2 * DIMENSION + n * DIMENSION
    candidate = Candidate(
        values[:DIMENSION],
        values[DIMENSION : 2 * DIMENSION],
        values[2 * DIMENSION : stop].reshape(n, DIMENSION),
        values[stop : stop + n],
        values[stop + n : stop + 2 * n],
        float(values[-4]),
        float(values[-3]),
        float(values[-2]),
        float(values[-1]),
        gain_125=header == GAIN_MAGIC,
    )
    if expected_version is not None and candidate.version != expected_version:
        raise ValueError("Candidate version differs from the pinned version")
    candidate.validate()
    return candidate
