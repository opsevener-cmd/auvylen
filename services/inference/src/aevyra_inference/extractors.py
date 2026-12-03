"""Versioned, first-party feature extraction, independent of scoring plugins.

No runtime downloads. Only the pinned, reviewed ONNX checkpoint is accepted.
"""

import hashlib
from collections.abc import Sequence
from io import BytesIO
from pathlib import Path
from typing import Protocol

from pydantic import JsonValue

from aevyra_inference.identifiers import BASELINE_EXTRACTOR

BASELINE = BASELINE_EXTRACTOR
MOBILENET = "mobilenetv3-small-imagenet-onnx-v1"
WEIGHT_FILE = "mobilenetv3-small-100-lamb-embedding-v1.onnx"
WEIGHT_SHA256 = "164c481657afe9d36e08ff58693df24e511b5bf1a07de9b9389dfc468eedd2a6"
WEIGHT_BYTES = 6_078_515
SOURCE_REVISION = "0df212b369a5385b16dfe513d5143a7311ea1ddc"
SOURCE_SHA256 = "266a294cbf3d119000a760bf5664a4d80a9674d0616b5cc0836b093d20c38249"
SOURCE = (
    "https://github.com/rwightman/pytorch-image-models/releases/download/v0.1-weights/"
    "mobilenetv3_small_100_lamb-266a294c.pth"
)
BATCH_SIZE = 8

# DINOv2 ViT-S/14 (Meta). "DINOv2 code and model weights are released under the Apache
# License 2.0" (github.com/facebookresearch/dinov2). Self-supervised on LVD-142M without
# labels. Source bytes/SHA-256 match the authors' file at the URL below.
DINOV2 = "dinov2-vits14-onnx-v1"
DINOV2_FILE = "dinov2-vits14-cls-meanpatch-embedding-v1.onnx"
DINOV2_SOURCE = "https://dl.fbaipublicfiles.com/dinov2/dinov2_vits14/dinov2_vits14_pretrain.pth"
DINOV2_SOURCE_SHA256 = "b938bf1bc15cd2ec0feacfe3a1bb553fe8ea9ca46a7e1d8d00217f29aef60cd9"
DINOV2_SOURCE_BYTES = 88_283_115
DINOV2_CODE_REVISION = "timm 1.0.30 vit_small_patch14_dinov2, img_size 224"
# Converted graph from the first reviewed export on the cloud host (2026-12-03): ONNX vs
# PyTorch max abs difference 6.88e-05 (tolerance 1e-4). See docs/pretrained-representation.md.
DINOV2_SHA256: str | None = "db8d8f8f7ba5c50fed8c3595481ab112e9be2939ef80e419be00f23baa813762"
DINOV2_BYTES: int | None = 86_650_559
DINOV2_DIMENSION = 768

# Whether the extractor's own weight licence allows a paid product. Evidence, not a switch:
# the release gate also needs the dataset's consent, age and licence evidence.
COMMERCIAL_EXTRACTORS = frozenset({BASELINE, DINOV2})


def dimension(identifier: str) -> int:
    if identifier == BASELINE:
        return 230
    if identifier == MOBILENET:
        return 1024
    if identifier == DINOV2:
        return DINOV2_DIMENSION
    raise ValueError("Unknown feature extractor")


def commercial_extractor(identifier: str) -> bool:
    dimension(identifier)
    return identifier in COMMERCIAL_EXTRACTORS


def manifest(identifier: str) -> dict[str, JsonValue]:
    dimension(identifier)
    if identifier == BASELINE:
        return {"id": BASELINE, "dimension": 230, "preprocessing": "rgb-grid-texture-v1"}
    if identifier == DINOV2:
        return {
            "id": DINOV2,
            "dimension": DINOV2_DIMENSION,
            "architecture": "DINOv2 ViT-S/14, frozen, self-supervised on LVD-142M (no labels)",
            "model_version": f"{DINOV2_CODE_REVISION}; ONNX opset 17",
            "source": DINOV2_SOURCE,
            "source_weight_sha256": DINOV2_SOURCE_SHA256,
            "source_weight_bytes": DINOV2_SOURCE_BYTES,
            "weight_sha256": DINOV2_SHA256,
            "weight_bytes": DINOV2_BYTES,
            "weight_license": "Apache-2.0 (Meta DINOv2 code and model weights)",
            "commercial_use": True,
            "code_licenses": (
                "DINOv2/timm/ONNX Apache-2.0; PyTorch BSD-3-Clause; "
                "ONNX Runtime MIT; NumPy BSD-3-Clause; Pillow MIT-CMU"
            ),
            "preprocessing": (
                "exif-transpose RGB; shorter edge 256 bicubic; center crop 224; float32 /255; NCHW"
            ),
            "mean": [0.485, 0.456, 0.406],
            "std": [0.229, 0.224, 0.225],
            "output": "768 features: final-norm CLS token (384) + mean of 256 patch tokens (384)",
            "graph_transform": (
                "timm checkpoint_filter_fn (pos_embed resampled to 16x16, mask_token dropped); "
                "torch 2.10.0+cpu legacy export; dynamic batch; opset 17"
            ),
            "export_toolchain": "timm==1.0.30; torch==2.10.0+cpu; onnx==1.22.0",
            "runtime": "onnxruntime==1.31.0; CPUExecutionProvider; sequential; 1 thread",
            "pillow": "12.3.0",
            "numpy": "2.5.4",
            "batch_size": BATCH_SIZE,
            "telemetry": "disabled",
        }
    return {
        "id": MOBILENET,
        "dimension": 1024,
        "architecture": "MobileNetV3-Small width 1.0, frozen ImageNet ILSVRC2012",
        "model_version": "timm mobilenetv3_small_100.lamb_in1k; timm 1.0.30; ONNX opset 17",
        "source": SOURCE,
        "source_revision": SOURCE_REVISION,
        "source_weight_sha256": SOURCE_SHA256,
        "source_weight_bytes": 10_256_237,
        "weight_sha256": WEIGHT_SHA256,
        "weight_bytes": WEIGHT_BYTES,
        "weight_license": "Apache-2.0",
        # Trained on ImageNet-1k, whose terms are non-commercial research only.
        "commercial_use": False,
        "code_licenses": (
            "timm/ONNX Apache-2.0; PyTorch/TorchVision BSD-3-Clause; "
            "ONNX Runtime MIT; NumPy BSD-3-Clause; Pillow MIT-CMU"
        ),
        "preprocessing": (
            "exif-transpose RGB; shorter edge 256 bicubic; center crop 224; float32 /255; NCHW"
        ),
        "mean": [0.485, 0.456, 0.406],
        "std": [0.229, 0.224, 0.225],
        "output": (
            "1024 penultimate features; global average pooling, conv_head, "
            "hardswish; classifier removed"
        ),
        "graph_transform": (
            "timm reset_classifier(0); torch 2.10.0+cpu legacy export; dynamic batch; opset 17"
        ),
        "export_toolchain": (
            "timm==1.0.30; torch==2.10.0+cpu; torchvision==0.25.0+cpu; onnx==1.22.0"
        ),
        "runtime": "onnxruntime==1.31.0; CPUExecutionProvider; sequential; 1 thread",
        "pillow": "12.3.0",
        "numpy": "2.5.4",
        "batch_size": BATCH_SIZE,
        "telemetry": "disabled",
    }


def pinned(identifier: str) -> tuple[str, str | None, int | None]:
    """File name, pinned SHA-256 and byte size of an ONNX extractor's reviewed graph."""
    if identifier == MOBILENET:
        return WEIGHT_FILE, WEIGHT_SHA256, WEIGHT_BYTES
    if identifier == DINOV2:
        return DINOV2_FILE, DINOV2_SHA256, DINOV2_BYTES
    raise ValueError("Unknown feature extractor")


def verified_weights(root: Path, identifier: str = MOBILENET) -> bytes:
    name, sha, size = pinned(identifier)
    path = root / name
    if sha is None or size is None:
        raise ValueError("Reviewed graph not pinned yet; unavailable until the first export")
    if not path.is_file() or path.stat().st_size != size:
        raise ValueError("Reviewed weights unavailable; ask the operator to install them")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise ValueError("Pretrained weight checksum mismatch")
    return data


def availability(identifier: str, root: Path) -> tuple[bool, str]:
    dimension(identifier)
    if identifier == BASELINE:
        return True, "Built-in handcrafted features"
    try:
        verified_weights(root, identifier)
    except (OSError, ValueError):
        return False, "Reviewed pretrained checkpoint missing, not pinned, or checksum invalid"
    return True, "Verified pretrained checkpoint installed"


class FeatureExtractor(Protocol):
    identifier: str

    def extract_batch(self, payloads: Sequence[bytes]) -> list[list[float]]: ...


class HandcraftedExtractor:
    identifier = BASELINE

    def extract_batch(self, payloads: Sequence[bytes]) -> list[list[float]]:
        from aevyra_inference.preference import extract

        if not 1 <= len(payloads) <= BATCH_SIZE:
            raise ValueError("Feature batch limit")
        return [extract(payload) for payload in payloads]


class OnnxExtractor:
    """A pinned ONNX embedding graph with 256/224 bicubic centre-crop preprocessing."""

    def __init__(self, root: Path, identifier: str = MOBILENET):
        self.identifier = identifier
        self.width = dimension(identifier)
        # Imports are worker-only: API availability checks never initialize an ML runtime,
        # and this module stays free of numpy/Pillow so the API can import it at startup.
        import numpy as np
        import onnxruntime as ort  # type: ignore[import-untyped]  # Upstream has no typing marker.
        from PIL import __version__ as pillow_version

        if ort.__version__ != "1.31.0" or pillow_version != "12.3.0" or np.__version__ != "2.5.4":
            raise ValueError("Extractor runtime version mismatch")
        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        # Return activation buffers after each run instead of keeping a growing arena: the
        # worker lives for days and handles one small batch at a time.
        options.enable_cpu_mem_arena = False
        self.session = ort.InferenceSession(
            verified_weights(root, identifier),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self.input_name = "images"

    def extract_batch(self, payloads: Sequence[bytes]) -> list[list[float]]:
        import numpy as np
        from PIL import Image, ImageOps

        if not 1 <= len(payloads) <= BATCH_SIZE:
            raise ValueError("Feature batch limit")
        prepared = []
        for payload in payloads:
            if len(payload) > 10 * 1024 * 1024:
                raise ValueError("Image size limit")
            with Image.open(BytesIO(payload), formats=["JPEG", "PNG"]) as image:
                if (
                    image.width > 4096
                    or image.height > 4096
                    or image.width * image.height > 16_000_000
                    or getattr(image, "n_frames", 1) != 1
                ):
                    raise ValueError("Image dimensions/frame limit")
                rgb = ImageOps.exif_transpose(image).convert("RGB")
                w, h = rgb.size
                # Bound resized memory even for hostile extremely narrow images.
                if max(w, h) / min(w, h) > 8:
                    raise ValueError("Image aspect ratio exceeds pretrained extractor limit (8:1)")
                size = (int(w * 256 / min(w, h)), int(h * 256 / min(w, h)))
                rgb = rgb.resize(size, Image.Resampling.BICUBIC)
                left, top = round((size[0] - 224) / 2), round((size[1] - 224) / 2)
                pixels = (
                    np.asarray(rgb.crop((left, top, left + 224, top + 224)), dtype=np.float32) / 255
                )
            pixels = (pixels - np.array([0.485, 0.456, 0.406], dtype=np.float32)) / np.array(
                [0.229, 0.224, 0.225], dtype=np.float32
            )
            prepared.append(pixels.transpose(2, 0, 1))
        values = np.asarray(self.session.run(None, {self.input_name: np.stack(prepared)})[0])
        values = values.reshape(len(payloads), -1)
        if values.shape != (len(payloads), self.width) or not np.isfinite(values).all():
            raise ValueError("Invalid pretrained features")
        return [[float(value) for value in row] for row in values]


def create_extractor(identifier: str, root: Path) -> FeatureExtractor:
    dimension(identifier)
    if identifier == BASELINE:
        return HandcraftedExtractor()
    return OnnxExtractor(root, identifier)


MobileNetExtractor = OnnxExtractor  # Former name, kept for existing imports.
