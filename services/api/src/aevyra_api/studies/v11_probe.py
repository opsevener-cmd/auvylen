"""Operator-only generated pixels. No uploaded photos, holdout, scores or HTTP route."""

import argparse
import json
import math
import sys
from io import BytesIO

from aevyra_contracts import EngineMetadata
from aevyra_inference import v11_candidate
from aevyra_inference.engine import EngineRegistry
from aevyra_inference.photo_ridge import PhotoRidge, clamp
from aevyra_inference.v11_predictor import GainPredictor
from PIL import Image
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from aevyra_api.commercial.state import DomainError
from aevyra_api.config import Settings
from aevyra_api.database import build_engine
from aevyra_api.photo_check.native import V1, Predictor
from aevyra_api.studies.v11_holdout import pair_predictions
from aevyra_api.studies.v11_seal_operator import candidate_store, checker


def probe(settings: Settings, engine: Engine, seal: str, expected: str) -> dict[str, object]:
    if not settings.research_mode or settings.public_pilot or not settings.study_collection_enabled:
        raise ValueError("Private research unavailable")
    EngineRegistry.check_policy(
        EngineMetadata(
            slug="auvylen-v11-private-probe",
            display_name="Auvylen private G125 generated image check",
            version=v11_candidate.GAIN_VERSION,
            licensing_status="Private research evaluation only",
            provenance="Pinned CLIP, V1 head and private G125 seal",
            commercial_allowed=False,
            research_allowed=True,
            production_enabled=False,
            synthetic=False,
        ),
        production=False,
        purpose="research",
    )
    store = candidate_store(settings)
    check = checker(engine, settings)
    item = store.open(seal, check_live=check)
    if item.grant.candidate_sha256 != expected:
        raise ValueError("Unexpected candidate pin")
    candidate = v11_candidate.load(
        item.candidate, expected, expected_version=v11_candidate.GAIN_VERSION
    )

    def live() -> None:
        store.open(seal, check_live=check)

    model = PhotoRidge(V1.root(settings))
    predictor: Predictor = GainPredictor(model.embedding, model.head.predict, candidate, live)
    images = []
    for size in ((224, 224), (320, 240), (240, 320)):
        buffer = BytesIO()
        Image.linear_gradient("L").resize(size).convert("RGB").save(buffer, format="PNG")
        images.append(buffer.getvalue())
    live()
    paired = pair_predictions(model.embedding, model.head.predict, candidate, images)
    for payload, row in zip(images, paired, strict=True):
        old = clamp(model.predict(payload))
        new = clamp(predictor.predict(payload))
        if not all(
            math.isclose(a, b, rel_tol=0, abs_tol=1e-10)
            for a, b in zip((old, new), row, strict=True)
        ):
            raise ValueError("Single and batch predictions differ")
    live()
    return {
        "status": "generated_probe_passed",
        "candidate_version": candidate.version,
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
