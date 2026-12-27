"""Owner-operated V1.1 and V1.2 seal lifecycle; the worker performs recurring cleanup."""

import argparse
import json
import sys
from collections.abc import Callable
from uuid import UUID

from aevyra_inference.photo_ridge import HEAD_SHA256, VERSION, VISION_SHA256
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from aevyra_api.config import Settings
from aevyra_api.database import build_engine
from aevyra_api.studies.legacy_photo_experiment import live_check
from aevyra_api.studies.migration_preflight import reviewed_manifest
from aevyra_api.studies.v11_seal import (
    Grant,
    HumanGrant,
    LiveCheck,
    RetainedGrant,
    Store,
    encode,
    parse_grant,
)
from aevyra_api.studies.v12_retention import check_retained, end


def candidate_store(settings: Settings, *, human_only: bool = False) -> Store:
    # The production Compose private volume contains uploads/ and models/.
    # The existing application artifact backup only archives those two trees.
    name = "v12-private-candidate" if human_only else "v11-private-candidate"
    root = settings.private_model_root.parent / name
    if any(
        root.resolve().is_relative_to(path.resolve())
        for path in (settings.private_upload_root, settings.private_model_root)
    ):
        raise ValueError("Private candidate must remain outside backed-up artifact roots")
    return Store(root, human_only=human_only)


def checker(engine: Engine, settings: Settings) -> LiveCheck:
    def check(raw: bytes, grant: Grant) -> None:
        if (
            not settings.research_mode
            or settings.public_pilot
            or not settings.study_collection_enabled
        ):
            raise ValueError("Private study research is unavailable")
        if isinstance(grant, RetainedGrant):
            check_retained(engine, settings, raw, grant)
            return
        review = reviewed_manifest(raw, grant.review_sha256)
        if isinstance(grant, HumanGrant):
            pins_match = grant.clip_vision_sha256 == VISION_SHA256
        else:
            pins_match = (
                grant.v1_head_sha256 == HEAD_SHA256 and grant.v1_vision_sha256 == VISION_SHA256
            )
        if (
            review.experiment_encoder != VERSION
            or not review.encoder_review_reference
            or review.source_revision != grant.source_revision
            or grant.valid_until > review.valid_until
            or not pins_match
        ):
            raise ValueError("Storage review exceeds the reviewed development scope")
        live_check(engine, "Test1", review, min_raters=settings.study_export_min_raters)

    return check


def prepare_sealer(
    engine: Engine,
    settings: Settings,
    review_raw: bytes,
    grant_raw: bytes,
    grant_pin: str,
    *,
    human_only: bool = False,
) -> Callable[[bytes], str]:
    store = candidate_store(settings, human_only=human_only)
    grant = parse_grant(grant_raw, grant_pin)
    if isinstance(grant, RetainedGrant) or isinstance(grant, HumanGrant) != human_only:
        raise ValueError("Storage review does not cover this model")
    check = checker(engine, settings)
    store.require_ready()
    check(review_raw, grant)

    def seal(candidate: bytes) -> str:
        return store.seal(encode(grant_raw, grant_pin, review_raw, candidate), check_live=check)

    return seal


def cleanup(engine: Engine, settings: Settings, *, human_only: bool = False) -> bool:
    store = candidate_store(settings, human_only=human_only)

    def reconcile(kept: UUID | None) -> None:
        end(engine, keep=kept)

    if not store.root.exists():
        if human_only:
            reconcile(None)  # A removed directory must not leave an authorization open.
        return False
    return store.purge(
        check_live=checker(engine, settings),
        reconcile=reconcile if human_only else None,
        finish_revoke=lambda: end_revocation(engine),
    )


def end_revocation(engine: Engine) -> None:
    end(engine, reason="permission_revoked")


def revoke(settings: Settings, *, human_only: bool) -> bool:
    """Record a V1.2 permission withdrawal, and delete the bytes even if recording fails."""
    store = candidate_store(settings, human_only=human_only)
    if not human_only:
        return store.revoke()

    def record() -> None:
        engine = build_engine(settings)
        try:
            end_revocation(engine)
        finally:
            engine.dispose()

    if not store.root.exists():
        record()
        return False
    return store.revoke(record=record)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v12", action="store_true")
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--prepare-directory", action="store_true")
    command.add_argument("--revoke", action="store_true")
    args = parser.parse_args()
    try:
        settings = Settings()
        if args.prepare_directory:
            # Exclusive creation: never chmod or modify an existing directory.
            candidate_store(settings, human_only=args.v12).root.mkdir(mode=0o700, exist_ok=False)
            result = {"status": "private_directory_prepared", "candidate_persisted": False}
        else:
            removed = revoke(settings, human_only=args.v12)
            result = {"status": "private_candidate_revoked", "removed": removed}
        print(json.dumps(result, sort_keys=True))
        return 0
    except (OSError, ValueError, RuntimeError, SQLAlchemyError) as exc:
        print(f"Private candidate operation refused: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
