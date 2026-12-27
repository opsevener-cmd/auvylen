"""Owner-operated switch of a live V1.2 seal to an independently reviewed retention period.

``--draft`` prints a private grant with empty evidence fields, never permission. A reviewer
completes it, and ``--grant`` with its trusted digest applies it once, before source expiry.
"""

import argparse
import json
import sys
from pathlib import Path
from uuid import uuid4

from aevyra_inference import v12_candidate
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from aevyra_api.commercial.state import DomainError
from aevyra_api.config import Settings
from aevyra_api.database import build_engine
from aevyra_api.studies.migration_preflight import reviewed_manifest
from aevyra_api.studies.models import Study
from aevyra_api.studies.v11_holdout import development_summary
from aevyra_api.studies.v11_seal import (
    MAX_GRANT_BYTES,
    RETAINED_FORMAT,
    HumanGrant,
    RetainedGrant,
    Sealed,
    digest,
    encode,
    parse_grant,
)
from aevyra_api.studies.v11_seal_operator import candidate_store, checker
from aevyra_api.studies.v12_retention import Summary, authorize, eligibility


def live_original(engine: Engine, settings: Settings, seal_pin: str) -> Sealed:
    item = candidate_store(settings, human_only=True).open(
        seal_pin, check_live=checker(engine, settings)
    )
    if not isinstance(item.grant, HumanGrant):
        raise ValueError("Only an original source-bound V1.2 seal can be retained")
    return item


def summarize(engine: Engine, settings: Settings, item: Sealed) -> bytes:
    """Recomputed from live source each time, so an operator cannot supply its contents."""
    review_pin = item.grant.review_sha256
    fingerprints, mean, median = development_summary(engine, settings, item.review, review_pin)
    study_id = reviewed_manifest(item.review, review_pin).source_id
    with Session(engine, autoflush=False) as session:
        study = session.get(Study, study_id)
        if study is None:
            raise ValueError("Development study missing")
        eligible = eligibility(session, study)
    return (
        Summary(
            study_id=study_id,
            minimum_raters=settings.study_export_min_raters,
            eligibility_sha256=eligible,
            fingerprints=sorted(fingerprints),
            mean=mean,
            median=median,
        )
        .model_dump_json()
        .encode()
    )


def draft(engine: Engine, settings: Settings, seal_pin: str) -> dict[str, object]:
    item = live_original(engine, settings, seal_pin)
    assert isinstance(item.grant, HumanGrant)
    return {
        "format": RETAINED_FORMAT,
        "scope": item.grant.scope,
        "authorization_id": str(uuid4()),
        "candidate_sha256": item.grant.candidate_sha256,
        "review_sha256": digest(summarize(engine, settings, item)),
        "source_revision": item.grant.source_revision,
        "clip_vision_sha256": item.grant.clip_vision_sha256,
        "prior_seal_sha256": item.sha256,
        "prior_review_sha256": item.grant.review_sha256,
        # Everything below is evidence that only the reviewer can supply.
        "permission_register_sha256": "",
        "subject_rights_reference": "",
        "rater_rights_reference": "",
        "encoder_rights_reference": "",
        "storage_review_reference": "",
        "withdrawal_review_reference": "",
        "valid_until": "",
        "permission_until": "",
        "backup_excluded": False,
        "post_expiry_embeddings_and_fingerprints": False,
        "private_evaluation_only": False,
    }


def retain(
    engine: Engine, settings: Settings, seal_pin: str, grant_raw: bytes, grant_pin: str
) -> dict[str, object]:
    grant = parse_grant(grant_raw, grant_pin)
    if not isinstance(grant, RetainedGrant) or grant.prior_seal_sha256 != seal_pin:
        raise ValueError("Retention grant does not cover this seal")
    prior = live_original(engine, settings, seal_pin)
    summary = summarize(engine, settings, prior)
    item = encode(grant_raw, grant_pin, summary, prior.candidate)
    pin = candidate_store(settings, human_only=True).renew(
        item,
        check_live=checker(engine, settings),
        authorize=lambda: authorize(engine, settings, summary, grant),
    )
    # Same receipt fields as sealing, so the holdout preregistration helper accepts it.
    return {
        "protocol": "v12-candidate-sealed-v1",
        "derived_retention": True,
        "candidate_version": v12_candidate.VERSION,
        "candidate_persisted": True,
        "candidate_seal_sha256": pin,
        "candidate_sha256": grant.candidate_sha256,
        "review_sha256": grant.review_sha256,
        "authorization_id": str(grant.authorization_id),
        "valid_until": grant.valid_until.isoformat(),
        "source_retention_changed": False,
        "permission_evidence_verified_by_code": False,
        "consumer_enabled": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seal-sha256", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--draft", action="store_true")
    mode.add_argument("--grant", type=Path)
    parser.add_argument("--grant-sha256")
    args = parser.parse_args()
    if (args.grant is None) != (args.grant_sha256 is None):
        parser.error("Use both the private grant path and its trusted digest")
    engine = None
    try:
        settings = Settings()
        engine = build_engine(settings)
        if args.draft:
            if sys.stdout.isatty():
                raise ValueError("Redirect the private draft into a protected file")
            result = draft(engine, settings, args.seal_sha256)
        else:
            with args.grant.open("rb") as source:
                raw = source.read(MAX_GRANT_BYTES + 1)
            result = retain(engine, settings, args.seal_sha256, raw, args.grant_sha256)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (DomainError, OSError, ValueError, RuntimeError, SQLAlchemyError) as exc:
        # Validation errors may contain private evidence; never echo inputs.
        print(f"Derived retention refused: {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
