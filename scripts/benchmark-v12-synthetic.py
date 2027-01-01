"""Benchmark generated PNG inputs and a deterministic synthetic V1.2 head on Linux."""

import argparse
import hashlib
import json
import resource
import time
from io import BytesIO
from pathlib import Path

import numpy as np
from aevyra_inference import v12_candidate as v12
from aevyra_inference.native import Array
from aevyra_inference.photo_ridge import ClipVision, pixels
from aevyra_inference.v12_predictor import V12Predictor
from PIL import Image


def synthetic_embedding(payload: bytes) -> Array:
    # Exercise real preprocessing. An optional pinned CLIP graph exercises ONNX too.
    return np.asarray(pixels(payload).ravel()[::293][: v12.DIMENSION], dtype=np.float64)


def synthetic_head(rows: int) -> v12.Candidate:
    rng = np.random.default_rng(42)
    return v12.Candidate(
        np.zeros(v12.DIMENSION),
        np.ones(v12.DIMENSION),
        rng.normal(size=(rows, v12.DIMENSION)),
        rng.normal(size=rows),
        rng.normal(size=rows),
        0.0,
        4.0,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=60)
    parser.add_argument("--rows", type=int, default=90)
    parser.add_argument("--encoder-dir", type=Path, help="Optional directory of the pinned ONNX")
    args = parser.parse_args()
    if not 2 <= args.repeat <= 1000 or not v12.MIN_PHOTOS <= args.rows <= v12.MAX_PHOTOS:
        parser.error("Repeat or fixture row count out of bounds")

    inputs = []
    for size in ((224, 224), (320, 240), (240, 320)):
        buffer = BytesIO()
        Image.linear_gradient("L").resize(size).convert("RGB").save(buffer, format="PNG")
        inputs.append(buffer.getvalue())

    checkpoint = v12.pack(synthetic_head(args.rows))
    started = time.perf_counter()
    head = v12.load(checkpoint, hashlib.sha256(checkpoint).hexdigest())
    embedding = ClipVision(args.encoder_dir).embedding if args.encoder_dir else synthetic_embedding
    predictor = V12Predictor(embedding, head)
    cold_started = time.perf_counter()
    predictor.predict(inputs[0])
    cold_finished = time.perf_counter()
    batch = predictor.predict_batch(inputs)
    single = [predictor.predict(payload) for payload in inputs]
    if not np.allclose(batch, single, rtol=0, atol=1e-10):
        raise ValueError("Synthetic single and batch predictions differ")

    samples = []
    for index in range(args.repeat):
        before = time.perf_counter()
        predictor.predict(inputs[index % len(inputs)])
        samples.append((time.perf_counter() - before) * 1000)
    print(
        json.dumps(
            {
                "encoder": "pinned_clip_cpu"
                if args.encoder_dir
                else "synthetic_preprocessing_only",
                "synthetic_rows": args.rows,
                "checkpoint_bytes": len(checkpoint),
                "predictor_setup_ms": round((cold_started - started) * 1000, 3),
                "first_prediction_ms": round((cold_finished - cold_started) * 1000, 3),
                "warm_median_ms": round(float(np.median(samples)), 3),
                "warm_p95_ms": round(float(np.percentile(samples, 95)), 3),
                "peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2),
                "samples": len(samples),
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
