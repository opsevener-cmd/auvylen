"""Operator-only generated pixels. No uploaded photos, holdout, scores or HTTP route."""

import argparse
import json
import sys
from io import BytesIO

import numpy as np
from aevyra_contracts import EngineMetadata
from aevyra_inference import v12_candidate
from aevyra_inference.engine import EngineRegistry
from aevyra_inference.photo_ridge import ClipVision
from PIL import Image
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from aevyra_api.commercial.state import DomainError
from aevyra_api.config import Settings
from aevyra_api.database import build_engine
from aevyra_api.studies.v11_seal_operator import candidate_store, checker


def probe(settings: Settings, engine: Engine, seal: str, expected: str) -> dict[str, object]:
    if not settings.research_mode or settings.public_pilot or not settings.study_collection_enabled:
        raise ValueError("Private research unavailable")
    EngineRegistry.check_policy(
        EngineMetadata(
            slug="auvylen-v12-private-probe",
            display_name="Auvylen private G125 generated image check",
            version=v12_candidate.VERSION,
            licensing_status="Private research evaluation only",
            provenance="Pinned CLIP and human-only G125 seal",
            commercial_allowed=False,
            research_allowed=True,
            production_enabled=False,
            synthetic=False,
        ),
        production=False,
        purpose="research",
    )
    store = candidate_store(settings, human_only=True)
    check = checker(engine, settings)
    item = store.open(seal, check_live=check)
    if item.grant.candidate_sha256 != expected:
        raise ValueError("Unexpected candidate pin")
    candidate = v12_candidate.load(item.candidate, expected)
    model = ClipVision(settings.private_model_root / "photo-check-beta")
    images = []
    for size in ((224, 224), (320, 240), (240, 320)):
        buffer = BytesIO()
        Image.linear_gradient("L").resize(size).convert("RGB").save(buffer, format="PNG")
        images.append(buffer.getvalue())
    vectors = []
    for payload in images:
        store.open(seal, check_live=check)
        vector = model.embedding(payload)
        norm = np.linalg.norm(vector)
        if not np.isfinite(norm) or norm <= 0:
            raise ValueError("Invalid CLIP embedding")
        vectors.append(vector / norm)
    batch = candidate.predict(np.stack(vectors))
    single = [candidate.predict(v[None, :])[0] for v in vectors]
    if not np.isfinite(batch).all() or not np.allclose(batch, single, rtol=0, atol=1e-10):
        raise ValueError("Single and batch predictions differ")
    store.open(seal, check_live=check)
    return {
        "status": "generated_probe_passed",
        "candidate_version": v12_candidate.VERSION,
        "legacy_head_used": False,
        "valid_until": item.grant.valid_until.isoformat(),
        "generated_inputs": len(images),
        "independent_holdout_evaluated": False,
        "consumer_enabled": False,
        "release_eligible": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seal-sha256", required=True)
    parser.add_argument("--candidate-sha256", required=True)
    args = parser.parse_args()
    engine = None
    try:
        settings = Settings()
        engine = build_engine(settings)
        result = probe(settings, engine, args.seal_sha256, args.candidate_sha256)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (DomainError, OSError, ValueError, RuntimeError, SQLAlchemyError) as exc:
        print(f"Private probe refused: {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
