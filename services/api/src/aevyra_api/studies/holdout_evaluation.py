"""One fixed candidate, one sealed independent holdout, aggregate-only research output."""

import argparse
import hashlib
import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from itertools import batched
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

import numpy as np
from aevyra_contracts import EngineMetadata
from aevyra_contracts.holdout import Digest
from aevyra_inference.engine import EngineRegistry
from aevyra_inference.extractors import BASELINE, DINOV2, create_extractor
from aevyra_inference.native import Array, NativeHead, metrics
from aevyra_inference.native_checkpoint import Manifest, load
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from aevyra_api.commercial.models import now
from aevyra_api.commercial.state import DomainError
from aevyra_api.config import Settings
from aevyra_api.credits.codes import aware
from aevyra_api.database import build_engine
from aevyra_api.research.storage import PrivateArtifactStore
from aevyra_api.studies import v12_holdout as human
from aevyra_api.studies.holdout_control import (
    COMPLETED,
    REGISTERED,
    STARTED,
    Entry,
    current_approval,
    custody,
    gate,
    live_entries,
    records,
)
from aevyra_api.studies.legacy_photo_experiment import decoded_digest
from aevyra_api.studies.models import Study, StudyAudit
from aevyra_api.studies.service import UNFILLED_PLACEHOLDER, Studies
from aevyra_api.studies.v11_holdout import FORMAT as PAIRED_FORMAT
from aevyra_api.studies.v11_holdout import V11Plan, comparison
from aevyra_api.studies.v11_holdout import prepare as prepare_pair
from aevyra_api.studies.v12_holdout import V12Plan

FORMAT = "auvylen-holdout-aggregate-v1"
MAX_PLAN_BYTES = 1024 * 1024
BATCH = 4
Score = Annotated[float, Field(ge=1, le=5, allow_inf_nan=False)]


class Plan(BaseModel):
    """Pinned before first holdout upload; training-only constants and image fingerprints."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    format: Literal["auvylen-holdout-aggregate-v1"] = "auvylen-holdout-aggregate-v1"
    study_id: UUID
    candidate_manifest_sha256: Digest
    development_collection_sha256: Digest
    encoder: str
    training_mean: Score
    training_median: Score
    development_photo_fingerprints: list[Digest] = Field(min_length=1, max_length=6000)
    development_review_reference: str = Field(min_length=3, max_length=200)


def parse_plan(raw: bytes, pin: str) -> Plan | V11Plan | V12Plan:
    if len(raw) > MAX_PLAN_BYTES or hashlib.sha256(raw).hexdigest() != pin:
        raise ValueError("Evaluation plan pin mismatch")
    parsed = json.loads(raw)
    if isinstance(parsed, dict) and parsed.get("format") == PAIRED_FORMAT:
        paired = V11Plan.model_validate_json(raw)
        paired.validate_pins()
        return paired
    if isinstance(parsed, dict) and parsed.get("format") == human.FORMAT:
        fixed = V12Plan.model_validate_json(raw)
        if len(set(fixed.development_photo_fingerprints)) != len(
            fixed.development_photo_fingerprints
        ):
            raise ValueError("Duplicate development fingerprints")
        return fixed
    plan = Plan.model_validate_json(raw)
    if (
        plan.encoder not in (BASELINE, DINOV2)
        or len(set(plan.development_photo_fingerprints)) != len(plan.development_photo_fingerprints)
        or UNFILLED_PLACEHOLDER.search(plan.development_review_reference)
        or any(ord(c) < 32 for c in plan.development_review_reference)
    ):
        raise ValueError("Invalid fixed evaluation plan")
    return plan


@dataclass(frozen=True)
class Snapshot:
    study_id: UUID
    fixture: bool
    seal: str
    revision: int
    registered_at: datetime
    approved_until: datetime
    approval_id: UUID
    actor_ref: str
    entries: tuple[Entry, ...]


def check_snapshot(
    data: Studies,
    session: Session,
    study: Study,
    plan: Plan | V11Plan | V12Plan,
    pin: str,
    seal: str,
) -> Snapshot:
    """Recompute the existing seal exactly; refuse changed/expired/unreviewed records."""
    gate(data.settings, study)
    user = custody(data, session, study)
    actor = data.actor_ref(study.id, user.id)
    registered = records(session, study, REGISTERED)
    approval = current_approval(session, study)
    consent = data.consent(session, study.id)
    if (
        study.id != plan.study_id
        or study.status != "SEALED"
        or study.sealed_at is None
        or study.seal_sha256 != seal
        or registered is None
        or approval is None
        or registered.actor_ref != actor
        or approval.actor_ref != actor
        or registered.details.get("plan_sha256") != pin
        or approval.details.get("plan_sha256") != pin
        or registered.details.get("candidate_manifest_sha256") != plan.candidate_manifest_sha256
        or approval.details.get("candidate_manifest_sha256") != plan.candidate_manifest_sha256
        or approval.details.get("seal_sha256") != seal
        or approval.details.get("consent_sha256") != consent.sha256
        or approval.details.get("reviewed_evaluation_only") is not True
        or not aware(registered.created_at) < aware(study.sealed_at) <= aware(approval.created_at)
    ):
        raise ValueError("Holdout seal or custody commitments are unavailable")
    until = datetime.fromisoformat(str(approval.details["valid_until"]))
    if until.tzinfo is None or until <= now():
        raise ValueError("Holdout evaluation approval expired")

    entries = live_entries(data, session, study, consent, aware(registered.created_at), until, seal)
    development = development_fingerprints(plan)
    if any({entry.pixel_sha256, entry.byte_sha256} & development for entry in entries):
        raise ValueError("Holdout photograph is not independent")
    return Snapshot(
        study.id,
        study.fixture_only,
        seal,
        study.revision,
        aware(registered.created_at),
        until,
        approval.id,
        actor,
        entries,
    )


def development_fingerprints(plan: Plan | V11Plan | V12Plan) -> set[str]:
    fingerprints = set(plan.development_photo_fingerprints)
    if isinstance(plan, V11Plan):
        fingerprints.update(plan.v1_photo_fingerprints)
    return fingerprints


def checked_candidate(
    plan: Plan, candidate: Path, settings: Settings, *, fixture: bool
) -> tuple[NativeHead, Manifest]:
    # This is evaluation of a pinned development candidate, deliberately not the
    # consumer engine loader or a release-gate override on a serving path.
    if not candidate.resolve().is_relative_to(settings.private_model_root.resolve()):
        raise ValueError("Evaluation candidate must stay in private model storage")
    if candidate.is_symlink():
        raise ValueError("Invalid candidate directory")
    head, item = load(candidate, plan.candidate_manifest_sha256, require_release=False)
    created = datetime.fromisoformat(item.created_at)
    if (
        created.tzinfo is None
        or item.encoder != plan.encoder
        or item.native_scale != (1, 5)
        or item.collection_sha256 != plan.development_collection_sha256
        or item.collection.synthetic != fixture
        or (not fixture and item.encoder != DINOV2)
    ):
        raise ValueError("Candidate does not match the preregistered development artifact")
    EngineRegistry.check_policy(
        EngineMetadata(
            slug="auvylen-heldout-evaluation",
            display_name="Auvylen sealed holdout evaluator",
            version=plan.candidate_manifest_sha256,
            licensing_status="Private research evaluation only",
            provenance="Preregistered pinned native ridge head and encoder",
            commercial_allowed=False,
            research_allowed=True,
            production_enabled=False,
            synthetic=fixture,
        ),
        production=False,
        purpose="research",
    )
    return head, item


def readiness(plan: Plan, candidate: Path, settings: Settings, *, fixture: bool) -> dict[str, Any]:
    """Check the pinned candidate on generated pixels without a holdout connection."""
    if not settings.research_mode or (
        fixture
        and settings.api_environment
        not in {
            "development",
            "test",
        }
    ):
        raise ValueError("Technical readiness unavailable in this environment")
    head, _ = checked_candidate(plan, candidate, settings, fixture=fixture)
    extractor = create_extractor(plan.encoder, settings.private_model_root / "pretrained")
    payload = BytesIO()
    Image.new("RGB", (224, 224), (48, 96, 144)).save(payload, format="PNG")
    features = np.asarray(extractor.extract_batch([payload.getvalue()]), dtype=np.float64)
    predictions = head.predict(features)
    if predictions.shape != (1,) or not np.isfinite(predictions).all():
        raise ValueError("Invalid generated readiness probe")
    return {
        "status": "technical_ready",
        "candidate_manifest_sha256": plan.candidate_manifest_sha256,
        "fixture_only": fixture,
        "authorization_checked": False,
    }


def read_payload(store: PrivateArtifactStore, study_id: UUID, entry: Entry) -> bytes:
    if entry.expires_at <= now():
        raise ValueError("Holdout photograph expired")
    raw = store.read(study_id, entry.artifact_id)
    if not raw or hashlib.sha256(raw).hexdigest() != entry.byte_sha256:
        raise ValueError("Holdout photograph integrity failure")
    return raw


def aggregate(
    snapshot: Snapshot, predicted: Array, plan: Plan | V11Plan | V12Plan
) -> dict[str, Any]:
    y = np.asarray([e.label for e in snapshot.entries], dtype=np.float64)
    groups = [str(e.subject) for e in snapshot.entries]
    unique = set(groups)
    if isinstance(plan, V11Plan):
        results = comparison(predicted, y, groups, plan)
    elif isinstance(plan, V12Plan):
        results = human.aggregate_human(predicted, y, groups, plan)
    else:
        if predicted.shape != y.shape or not np.isfinite(predicted).all():
            raise ValueError("Invalid holdout predictions")
        error = np.abs(predicted - y)
        subjects = np.asarray(groups)
        results = {
            "validation": metrics(predicted, y),
            "subject_macro_mae": float(
                np.mean([error[subjects == s].mean() for s in sorted(unique)])
            ),
            "development_mean_baseline": metrics(np.full(len(y), plan.training_mean), y),
            "development_median_baseline": metrics(np.full(len(y), plan.training_median), y),
        }
    return {
        "protocol": plan.format,
        "fixture_only": snapshot.fixture,
        "photos": len(y),
        "subjects": len(unique),
        "primary_ratings": sum(e.ratings for e in snapshot.entries),
        **results,
        "holdout_seal_sha256": snapshot.seal,
        "source_revision": snapshot.revision,
        "candidate_manifest_sha256": plan.candidate_manifest_sha256,
        "independent_holdout_evaluated": not snapshot.fixture,
        "synthetic_rehearsal": snapshot.fixture,
        "s1_sample_floor_met": (
            not snapshot.fixture
            and len(unique) >= 200
            and all(e.ratings >= 30 for e in snapshot.entries)
        ),
        "permission_evidence_verified_by_code": False,
        "commercial_clearance": False,
        "release_eligible": False,
        "consumer_enabled": False,
        "checkpoint_written": False,
        "individual_results_written": False,
    }


def run(
    data: Studies,
    plan: Plan | V11Plan | V12Plan,
    pin: str,
    seal: str,
    candidate: Path | None,
    *,
    fixture: bool,
    preflight: bool = False,
    engine: Engine | None = None,
    historical_inventory: Path | None = None,
) -> dict[str, Any]:
    # Verify the exact private paired candidate and its development authorization
    # before obtaining any holdout records, even for a completed report retrieval.
    runtime = None
    if isinstance(plan, V12Plan):
        if candidate is not None or historical_inventory is not None:
            raise ValueError("V1.2 requires only its private seal")
        if not fixture and not data.settings.study_holdout_real_evaluation_enabled:
            raise ValueError("Real holdout evaluation unavailable")
        runtime = human.prepare(plan, data.settings, engine, fixture=fixture)
    elif isinstance(plan, V11Plan):
        if candidate is not None:
            raise ValueError("Paired evaluation uses the protected candidate slot")
        if not fixture and not data.settings.study_holdout_real_evaluation_enabled:
            raise ValueError("Real holdout evaluation unavailable")
        runtime = prepare_pair(plan, data.settings, engine, historical_inventory, fixture=fixture)
    elif candidate is None or historical_inventory is not None:
        raise ValueError("Native holdout evaluation requires its own candidate directory")

    def live_candidate() -> None:
        if runtime is not None:
            runtime.check_live()

    # Lock the study for each short transaction; do not hold it during inference.
    def checked(session: Session) -> tuple[Study, Snapshot]:
        study = data.study(session, plan.study_id)
        result = check_snapshot(data, session, study, plan, pin, seal)
        if result.fixture != fixture:
            raise ValueError("Explicit evaluation mode does not match the holdout")
        return study, result

    live_candidate()
    with data.sessions.begin() as session:
        study, snapshot = checked(session)
        if completed := records(session, study, COMPLETED):
            # Repeat requests retrieve only the identical historical aggregate;
            # never rerun predictions or permit a different model on this seal.
            if (
                completed.details.get("plan_sha256") != pin
                or completed.details.get("seal_sha256") != seal
                or completed.actor_ref != snapshot.actor_ref
            ):
                raise ValueError("Holdout was already evaluated")
            result = completed.details.get("report")
            if not isinstance(result, dict):
                raise ValueError("Invalid completed aggregate")
            live_candidate()
            return dict(result)
        if records(session, study, STARTED):
            raise ValueError("An evaluation attempt was already claimed")

    predict: Callable[[Sequence[bytes]], Array]
    if runtime is not None:
        if runtime.valid_until < snapshot.approved_until:
            raise ValueError("Candidate authorization ends before holdout approval")
        created_at = runtime.created_at
        predict = runtime.predict
    else:
        if not isinstance(plan, Plan) or candidate is None:
            raise ValueError("Native candidate is missing")
        head, manifest = checked_candidate(plan, candidate, data.settings, fixture=fixture)
        created_at = datetime.fromisoformat(manifest.created_at)
        extractor = create_extractor(plan.encoder, data.settings.private_model_root / "pretrained")

        def native_predict(payloads: Sequence[bytes]) -> Array:
            x = np.asarray(extractor.extract_batch(list(payloads)), dtype=np.float64)
            return head.predict(x)

        predict = native_predict

    if created_at > snapshot.registered_at:
        raise ValueError("Candidate does not predate plan registration")
    store = PrivateArtifactStore(data.settings.private_upload_root / "study-holdout")
    # A no-inference preflight checks actual stored artifacts and decoded duplicates.
    # Do it before the one-shot claim so ordinary setup failures can be corrected.
    seen = development_fingerprints(plan)
    for batch in batched(snapshot.entries, BATCH):
        live_candidate()
        with data.sessions.begin() as session:
            _, current = checked(session)
            if current != snapshot:
                raise ValueError("Holdout changed during preflight")
        for entry in batch:
            digest = decoded_digest(read_payload(store, snapshot.study_id, entry))
            if digest in seen:
                raise ValueError("Duplicate decoded holdout portrait")
            seen.add(digest)
    live_candidate()
    if preflight:
        with data.sessions.begin() as session:
            _, current = checked(session)
            if current != snapshot:
                raise ValueError("Holdout changed during preflight")
        live_candidate()
        return {
            "status": "ready_for_fixed_aggregate",
            "fixture_only": snapshot.fixture,
            "photos": len(snapshot.entries),
            "subjects": len({e.subject for e in snapshot.entries}),
            "primary_ratings": sum(e.ratings for e in snapshot.entries),
            "release_eligible": False,
            "individual_results_written": False,
        }

    binding = {"plan_sha256": pin, "seal_sha256": seal, "approval_id": str(snapshot.approval_id)}
    with data.sessions.begin() as session:
        study, current = checked(session)
        if current != snapshot or records(session, study, STARTED):
            raise ValueError("Holdout changed or already claimed")
        session.add(
            StudyAudit(
                study_id=study.id,
                actor_ref=snapshot.actor_ref,
                action=STARTED,
                details=binding,
            )
        )

    all_predictions: list[Array] = []
    for batch in batched(snapshot.entries, BATCH):
        live_candidate()
        with data.sessions.begin() as session:
            _, current = checked(session)
            if current != snapshot:
                raise ValueError("Holdout changed during evaluation")
        payloads = [read_payload(store, snapshot.study_id, entry) for entry in batch]
        values = predict(payloads)
        payloads.clear()
        expected_shape = (len(batch), 2) if isinstance(plan, V11Plan) else (len(batch),)
        if values.shape != expected_shape or not np.isfinite(values).all():
            raise ValueError("Invalid holdout prediction count or values")
        all_predictions.append(values)
        live_candidate()

    report = aggregate(snapshot, np.concatenate(all_predictions), plan)
    report["plan_sha256"] = pin
    # Audit and final live seal check are atomic with respect to holdout mutations.
    live_candidate()
    with data.sessions.begin() as session:
        study, current = checked(session)
        attempt = records(session, study, STARTED)
        if (
            current != snapshot
            or records(session, study, COMPLETED)
            or attempt is None
            or attempt.actor_ref != snapshot.actor_ref
            or attempt.details != binding
        ):
            raise ValueError("Holdout changed before report publication")
        session.add(
            StudyAudit(
                study_id=study.id,
                actor_ref=snapshot.actor_ref,
                action=COMPLETED,
                details={**binding, "report": report},
            )
        )
    live_candidate()
    with data.sessions.begin() as session:
        _, current = checked(session)
        if current != snapshot:
            raise ValueError("Holdout changed before returning report")
    live_candidate()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan-sha256", required=True)
    parser.add_argument("--seal-sha256")
    parser.add_argument("--candidate-dir", type=Path)
    parser.add_argument("--historical-v1-inventory", type=Path)
    parser.add_argument("--mode", required=True, choices=("fixture", "real"))
    stage = parser.add_mutually_exclusive_group()
    stage.add_argument("--preflight-only", action="store_true")
    stage.add_argument("--readiness-only", action="store_true")
    args = parser.parse_args()
    if not args.readiness_only and args.seal_sha256 is None:
        parser.error("--seal-sha256 is required for preflight and evaluation")
    engine = None
    try:
        plan = parse_plan(sys.stdin.buffer.read(MAX_PLAN_BYTES + 1), args.plan_sha256)
        settings = Settings()
        if isinstance(plan, V11Plan):
            if args.candidate_dir is not None or args.historical_v1_inventory is None:
                raise ValueError("Paired plan requires its reviewed historical V1 inventory")
            if args.mode != "real":
                raise ValueError("Paired fixture execution is restricted to isolated tests")
        elif isinstance(plan, V12Plan):
            if (
                args.candidate_dir is not None
                or args.historical_v1_inventory is not None
                or args.mode != "real"
            ):
                raise ValueError("V1.2 requires real mode and only its private seal")
        elif args.candidate_dir is None or args.historical_v1_inventory is not None:
            raise ValueError("Native plan requires its own candidate directory")
        if args.readiness_only and isinstance(plan, Plan):
            if args.candidate_dir is None:
                raise ValueError("Native readiness requires a candidate directory")
            result = readiness(plan, args.candidate_dir, settings, fixture=args.mode == "fixture")
            print(json.dumps(result, sort_keys=True, allow_nan=False))
            return 0
        engine = build_engine(settings)
        if args.readiness_only and isinstance(plan, (V11Plan, V12Plan)):
            if isinstance(plan, V12Plan):
                pair = human.prepare(plan, settings, engine, fixture=False)
                shape: tuple[int, ...] = (1,)
            else:
                pair = prepare_pair(
                    plan, settings, engine, args.historical_v1_inventory, fixture=False
                )
                shape = (1, 2)
            payload = BytesIO()
            Image.new("RGB", (224, 224), (48, 96, 144)).save(payload, format="PNG")
            predicted = pair.predict([payload.getvalue()])
            if predicted.shape != shape or not np.isfinite(predicted).all():
                raise ValueError("Invalid generated readiness probe")
            pair.check_live()
            print(
                json.dumps(
                    {
                        "status": "technical_ready",
                        "protocol": plan.format,
                        "candidate_manifest_sha256": plan.candidate_manifest_sha256,
                        "development_authorization_checked": True,
                        "holdout_authorization_checked": False,
                    },
                    sort_keys=True,
                    allow_nan=False,
                )
            )
            return 0
        data = Studies(sessionmaker(engine, expire_on_commit=False), settings)
        result = run(
            data,
            plan,
            args.plan_sha256,
            args.seal_sha256,
            args.candidate_dir,
            fixture=args.mode == "fixture",
            preflight=args.preflight_only,
            engine=engine,
            historical_inventory=args.historical_v1_inventory,
        )
        print(json.dumps(result, sort_keys=True, allow_nan=False))
        return 0
    except (
        DomainError,
        OSError,
        ImportError,
        KeyError,
        TypeError,
        ValueError,
        RuntimeError,
        SQLAlchemyError,
        Image.DecompressionBombError,
    ) as exc:
        print(f"Holdout evaluation refused: {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
