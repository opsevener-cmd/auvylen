"""Operator-only, CPU-only reproducible export of the reviewed pretrained checkpoint.

Use the isolated export environment documented in docs/pretrained-representation.md.
The website and research worker never download or execute this conversion toolchain.
"""

import argparse
import hashlib
import os
import tempfile
import urllib.request
from pathlib import Path

SOURCE = (
    "https://github.com/rwightman/pytorch-image-models/releases/download/v0.1-weights/"
    "mobilenetv3_small_100_lamb-266a294c.pth"
)
SOURCE_SHA = "266a294cbf3d119000a760bf5664a4d80a9674d0616b5cc0836b093d20c38249"
SOURCE_BYTES = 10_256_237
EXPORT_SHA = "164c481657afe9d36e08ff58693df24e511b5bf1a07de9b9389dfc468eedd2a6"
# DINOv2 ViT-S/14 (Apache-2.0 code and weights, Meta). Mirrors aevyra_inference.extractors.
DINOV2_SOURCE = "https://dl.fbaipublicfiles.com/dinov2/dinov2_vits14/dinov2_vits14_pretrain.pth"
DINOV2_SOURCE_SHA = "b938bf1bc15cd2ec0feacfe3a1bb553fe8ea9ca46a7e1d8d00217f29aef60cd9"
DINOV2_SOURCE_BYTES = 88_283_115
# First reviewed export, 2026-12-03.
DINOV2_EXPORT_SHA: str | None = "db8d8f8f7ba5c50fed8c3595481ab112e9be2939ef80e419be00f23baa813762"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--source-file", type=Path)
    source.add_argument("--download", action="store_true")
    parser.add_argument(
        "--diagnose", action="store_true", help="Print public graph signatures on mismatch"
    )
    parser.add_argument("--extractor", choices=["mobilenet", "dinov2"], default="mobilenet")
    args = parser.parse_args()
    if args.extractor == "dinov2":
        export_dinov2(args)
        return
    if args.output.exists():
        if hashlib.sha256(args.output.read_bytes()).hexdigest() != EXPORT_SHA:
            raise SystemExit("Existing export checksum mismatch; refusing overwrite")
        print("Existing export matches reviewed checksum; unchanged.")
        return
    import onnx
    import timm
    import torch
    import torchvision

    if (timm.__version__, torch.__version__, torchvision.__version__, onnx.__version__) != (
        "1.0.30",
        "2.10.0+cpu",
        "0.25.0+cpu",
        "1.22.0",
    ):
        raise SystemExit("Use the exact reviewed CPU export toolchain")
    args.output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix=".export-", dir=args.output.parent) as temporary:
        directory = Path(temporary)
        raw = directory / "reviewed-source.pth"
        if args.source_file:
            with args.source_file.open("rb") as file:
                payload = file.read(SOURCE_BYTES + 1)
        else:
            # Honor managed proxy/CA policy, validate TLS, bound the received bytes.
            with urllib.request.urlopen(SOURCE, timeout=60) as response:
                payload = response.read(SOURCE_BYTES + 1)
        if len(payload) != SOURCE_BYTES or hashlib.sha256(payload).hexdigest() != SOURCE_SHA:
            raise SystemExit("Source checkpoint size/checksum mismatch")
        raw.write_bytes(payload)
        os.chmod(raw, 0o600)
        torch.set_num_threads(1)
        model = timm.create_model("mobilenetv3_small_100.lamb_in1k", pretrained=False)
        # Never allow arbitrary Python object deserialization or checkpoint code execution.
        model.load_state_dict(torch.load(raw, map_location="cpu", weights_only=True), strict=True)
        model.reset_classifier(0)
        model.eval()
        tensor = torch.linspace(0, 1, 3 * 224 * 224).reshape(1, 3, 224, 224)
        staged = directory / "embedding.onnx"
        torch.onnx.export(
            model,
            tensor,
            staged,
            input_names=["images"],
            output_names=["embedding"],
            dynamic_axes={"images": {0: "batch"}, "embedding": {0: "batch"}},
            opset_version=17,
            dynamo=False,
            external_data=False,
        )
        onnx.checker.check_model(onnx.load(staged))
        if hashlib.sha256(staged.read_bytes()).hexdigest() != EXPORT_SHA:
            if args.diagnose:
                import json

                graph = onnx.load(staged)
                signatures = {
                    item.name: {
                        "sha": hashlib.sha256(item.raw_data).hexdigest(),
                        "first": onnx.numpy_helper.to_array(item).reshape(-1)[:4].tolist(),
                    }
                    for item in graph.graph.initializer
                }
                for item in graph.graph.initializer:
                    item.raw_data = b""
                print(
                    json.dumps(
                        {
                            "tensors": signatures,
                            "structure_sha256": hashlib.sha256(
                                graph.SerializeToString()
                            ).hexdigest(),
                        }
                    )
                )
            raise SystemExit(
                "Export differs from reviewed graph; do not silently change versions. "
                f"Observed SHA-256: {hashlib.sha256(staged.read_bytes()).hexdigest()}"
            )
        os.chmod(staged, 0o600)
        os.link(staged, args.output)  # Atomic publication; no overwrite.
    print("CPU embedding export verified:", EXPORT_SHA)


def read_source(args: argparse.Namespace, url: str, size: int, sha: str) -> bytes:
    if args.source_file:
        with args.source_file.open("rb") as file:
            payload = file.read(size + 1)
    else:
        # Honor managed proxy/CA policy, validate TLS, bound the received bytes.
        with urllib.request.urlopen(url, timeout=120) as response:
            payload = response.read(size + 1)
    if len(payload) != size or hashlib.sha256(payload).hexdigest() != sha:
        raise SystemExit("Source checkpoint size/checksum mismatch")
    return payload


def export_dinov2(args: argparse.Namespace) -> None:
    """Frozen DINOv2 ViT-S/14 at 224x224: final-norm CLS token + mean patch token (768)."""
    if args.output.exists():
        if DINOV2_EXPORT_SHA is None:
            raise SystemExit("Output exists and no reviewed checksum is pinned; refusing")
        if hashlib.sha256(args.output.read_bytes()).hexdigest() != DINOV2_EXPORT_SHA:
            raise SystemExit("Existing export checksum mismatch; refusing overwrite")
        print("Existing export matches reviewed checksum; unchanged.")
        return
    import numpy as np
    import onnx
    import onnxruntime as ort
    import timm
    import torch
    from timm.models.vision_transformer import checkpoint_filter_fn

    versions = (timm.__version__, torch.__version__, onnx.__version__, ort.__version__)
    if versions != ("1.0.30", "2.10.0+cpu", "1.22.0", "1.31.0"):
        raise SystemExit(
            "Use the exact reviewed CPU export toolchain: need timm 1.0.30, torch 2.10.0+cpu, "
            f"onnx 1.22.0, onnxruntime 1.31.0; found {' '.join(versions)}"
        )
    args.output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix=".export-", dir=args.output.parent) as temporary:
        directory = Path(temporary)
        raw = directory / "reviewed-source.pth"
        raw.write_bytes(read_source(args, DINOV2_SOURCE, DINOV2_SOURCE_BYTES, DINOV2_SOURCE_SHA))
        os.chmod(raw, 0o600)
        torch.set_num_threads(1)
        backbone = timm.create_model(
            "vit_small_patch14_dinov2", pretrained=False, img_size=224, num_classes=0
        )
        # weights_only: never deserialize arbitrary Python objects from the checkpoint.
        state = torch.load(raw, map_location="cpu", weights_only=True)
        # Drops the unused mask token and resamples pos_embed from 37x37 to 16x16.
        backbone.load_state_dict(checkpoint_filter_fn(state, backbone), strict=True)
        backbone.eval()

        class Embedding(torch.nn.Module):
            def __init__(self, inner: torch.nn.Module):
                super().__init__()
                self.inner = inner

            def forward(self, images: torch.Tensor) -> torch.Tensor:
                tokens = self.inner.forward_features(images)  # [batch, 1 + 256, 384], normed
                return torch.cat([tokens[:, 0], tokens[:, 1:].mean(dim=1)], dim=1)

        model = Embedding(backbone).eval()
        tensor = torch.linspace(-2, 2, 2 * 3 * 224 * 224).reshape(2, 3, 224, 224)
        staged = directory / "embedding.onnx"
        with torch.no_grad():
            expected = model(tensor).numpy()
            torch.onnx.export(
                model,
                tensor,
                staged,
                input_names=["images"],
                output_names=["embedding"],
                dynamic_axes={"images": {0: "batch"}, "embedding": {0: "batch"}},
                opset_version=17,
                dynamo=False,
                external_data=False,
            )
        onnx.checker.check_model(onnx.load(staged))
        session = ort.InferenceSession(str(staged), providers=["CPUExecutionProvider"])
        observed = session.run(None, {"images": tensor.numpy()})[0]
        difference = float(np.abs(observed - expected).max())
        if observed.shape != (2, 768) or not difference < 1e-4:
            raise SystemExit(f"ONNX output differs from PyTorch (max abs {difference:.3g})")
        digest = hashlib.sha256(staged.read_bytes()).hexdigest()
        if DINOV2_EXPORT_SHA is not None and digest != DINOV2_EXPORT_SHA:
            raise SystemExit(f"Export differs from reviewed graph. Observed SHA-256: {digest}")
        os.chmod(staged, 0o600)
        os.link(staged, args.output)  # Atomic publication; no overwrite.
    print(f"DINOv2 embedding export: max abs difference vs PyTorch {difference:.3g}")
    print(f"sha256 {digest}")
    print(f"bytes {args.output.stat().st_size}")


if __name__ == "__main__":
    main()
