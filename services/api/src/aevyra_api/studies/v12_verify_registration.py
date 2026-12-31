"""Verify existing V1.2 registration and retained development seal without evaluation."""

import hashlib
import json
import math
import sys

from aevyra_inference import v12_candidate
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from aevyra_api.commercial.state import DomainError
from aevyra_api.config import Settings
from aevyra_api.database import build_engine
from aevyra_api.studies import holdout_control
from aevyra_api.studies.holdout_evaluation import MAX_PLAN_BYTES
from aevyra_api.studies.models import Study
from aevyra_api.studies.v11_seal_operator import candidate_store, checker
from aevyra_api.studies.v12_holdout import V12Plan
from aevyra_api.studies.v12_retention import retained_constants


def verify(engine: Engine, settings: Settings, raw: bytes) -> None:
    if len(raw) > MAX_PLAN_BYTES:
        raise ValueError("Plan exceeds size limit")
    plan = V12Plan.model_validate_json(raw)
    with Session(engine, autoflush=False) as session:
        if engine.dialect.name == "postgresql":
            session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        study = session.get(Study, plan.study_id)
        if study is None or study.partition != "holdout" or study.fixture_only:
            raise ValueError("Plan must refer to a real holdout study")
        record = holdout_control.records(session, study, holdout_control.REGISTERED)
        if record is None or record.details != {
            "plan_sha256": hashlib.sha256(raw).hexdigest(),
            "candidate_manifest_sha256": plan.candidate_manifest_sha256,
        }:
            raise ValueError("Plan bytes differ from registration")

    store = candidate_store(settings, human_only=True)
    item = store.open(plan.candidate_manifest_sha256, check_live=checker(engine, settings))
    if (
        item.grant.candidate_sha256 != plan.candidate_sha256
        or item.grant.review_sha256 != plan.development_collection_sha256
    ):
        raise ValueError("Plan differs from retained candidate")
    fingerprints, mean, median = retained_constants(item)
    head = v12_candidate.load(item.candidate, plan.candidate_sha256)
    if (
        sorted(fingerprints) != sorted(plan.development_photo_fingerprints)
        or mean != plan.training_mean
        or median != plan.training_median
        or not math.isclose(head.target_mean, 1 + 1.5 * (mean - 1), rel_tol=0, abs_tol=1e-12)
    ):
        raise ValueError("Plan differs from retained development metadata")


def main() -> int:
    engine = None
    try:
        settings = Settings()
        engine = build_engine(settings)
        verify(engine, settings, sys.stdin.buffer.read(MAX_PLAN_BYTES + 1))
        print(json.dumps({"registered_plan_verified": True}))
        return 0
    except (DomainError, OSError, RuntimeError, ValueError, SQLAlchemyError) as exc:
        print(f"Registration verification refused ({type(exc).__name__})", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
