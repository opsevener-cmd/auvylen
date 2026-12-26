"""Pinned CPU-only photo-check beta. Import lazily, only for eligible portraits."""

import hashlib
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import numpy as np
import numpy.typing as npt
import onnxruntime as ort  # type: ignore[import-untyped]
from PIL import Image, ImageOps

VERSION = "clip-b32-q8-ridge-all197-v1"
HEAD = "model_ridge_clip_calibrated_all197.npz"
VISION = "vision_model_quantized.onnx"
HEAD_SHA256 = "ae9ed1b5cf9e49b1817be115c96255cc56a8c6b3606fdc8af0b16749c252acca"
VISION_SHA256 = "583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299"
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)
SIDE = 224


def pixels(payload: bytes) -> npt.NDArray[np.float32]:
    """Already validated upload. Preserve CLIP's shortest-edge resize and integer crop."""
    with Image.open(BytesIO(payload), formats=["JPEG", "PNG"]) as image:
        rgb = ImageOps.exif_transpose(image).convert("RGB")
    w, h = rgb.size
    short = min(w, h)
    width, height = w * SIDE // short, h * SIDE // short
    if max(width, height) > 4096:  # Avoid extreme expansion of a narrow strip.
        raise ValueError("Invalid portrait aspect ratio")
    resized = rgb.resize((width, height), Image.Resampling.BICUBIC)
    x, y = (width - SIDE) // 2, (height - SIDE) // 2
    crop = resized.crop((x, y, x + SIDE, y + SIDE))
    values = (np.asarray(crop, dtype=np.float32) / 255.0 - MEAN) / STD
    return np.ascontiguousarray(values.transpose(2, 0, 1)[None])


@dataclass(frozen=True)
class Ridge:
    coef: npt.NDArray[np.float64]
    intercept: float

    @classmethod
    def load(cls, path: Path) -> "Ridge":
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != HEAD_SHA256:
            raise ValueError("Unexpected Ridge checkpoint")
        with np.load(BytesIO(data), allow_pickle=False) as weights:
            coef, intercept = weights["coef"], weights["intercept"]
            if coef.shape != (512,) or intercept.shape != ():
                raise ValueError("Invalid Ridge dimensions")
            return cls(coef, float(intercept))

    def predict(self, embedding: npt.ArrayLike) -> float:
        vector = np.asarray(embedding, dtype=np.float64)
        if vector.shape != (512,) or not np.isfinite(vector).all():
            raise ValueError("Invalid CLIP embedding")
        norm = np.linalg.norm(vector)
        if norm:
            vector = vector / norm
        # The supplied coefficients already include calibration.
        return float(vector @ self.coef + self.intercept)


def clamp(raw: float) -> float:
    if not np.isfinite(raw):
        raise ValueError("Invalid Ridge prediction")
    return min(7.0, max(1.0, raw))


class ClipVision:
    """Verified CLIP encoder without reading a rating head."""

    def __init__(self, root: Path) -> None:
        path = root / VISION
        with path.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != VISION_SHA256:
                raise ValueError("Unexpected vision encoder")
        options = ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        options.enable_cpu_mem_arena = False
        options.log_severity_level = 4
        self.session = ort.InferenceSession(
            str(path), sess_options=options, providers=["CPUExecutionProvider"]
        )

    def embedding(self, payload: bytes) -> npt.NDArray[np.float64]:
        (output,) = self.session.run(["image_embeds"], {"pixel_values": pixels(payload)})
        if output.shape != (1, 512) or not output.any():
            raise ValueError("Invalid image embedding")
        return np.asarray(output[0], dtype=np.float64)


class PhotoRidge(ClipVision):
    def __init__(self, root: Path) -> None:
        self.head = Ridge.load(root / HEAD)
        super().__init__(root)

    def predict(self, payload: bytes) -> float:
        return self.head.predict(self.embedding(payload))


@lru_cache(maxsize=1)
def load_model(root: Path) -> PhotoRidge:
    # Call under the API's inference lock. No images or embeddings enter the cache.
    return PhotoRidge(root)
