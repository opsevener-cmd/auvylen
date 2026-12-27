"""Operator preflight only. The independent custodian registers through the authenticated UI."""

import argparse
import hashlib
import json
import os
import stat
import sys
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from uuid import UUID

import numpy as np
from aevyra_contracts.holdout import Digest
from PIL import Image
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from aevyra_api.commercial.state import DomainError
from aevyra_api.config import Settings
from aevyra_api.database import build_engine
from aevyra_api.studies import holdout_control as control
from aevyra_api.studies import v12_holdout as human
from aevyra_api.studies.holdout_evaluation import parse_plan
from aevyra_api.studies.migration_preflight import EvidenceRef
from aevyra_api.studies.models import ConsentVersion, Photo, Study, StudyAudit
from aevyra_api.studies.service import Studies


class Inputs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    candidate_seal_sha256: Digest
    candidate_sha256: Digest
    review_sha256: Digest
    development_review_reference: EvidenceRef
    subject_overlap_review_reference: EvidenceRef


@dataclass(frozen=True)
class Check:
    study_id: UUID | None
    revision: int | None
    consent_id: UUID | None
    custodian_id: UUID | None
    blockers: tuple[str, ...]

    def summary(self) -> dict[str, object]:
        return {
            "status": "blocked" if self.blockers else "ready_to_prepare",
            "blockers": list(self.blockers),
            "registration_performed": False,
            "holdout_evaluated": False,
        }


def inspect_study(data: Studies, session: Session, title: str) -> Check:
    matches = session.scalars(select(Study).where(Study.title == title).limit(2)).all()
    if len(matches) != 1:
        reason = "ambiguous_title" if matches else "study_missing"
        return Check(None, None, None, None, (reason,))
    study = matches[0]
    blockers = []
    if study.partition != "holdout":
        blockers.append("wrong_partition")
    if study.fixture_only:
        blockers.append("fixture_only")
    if study.status not in {"DRAFT", "PAUSED", "OPEN"} or study.sealed_at is not None:
        blockers.append("study_closed")
    if session.scalar(
        select(Photo.id).where(Photo.study_id == study.id).limit(1)
    ) or session.scalar(
        select(StudyAudit.id)
        .where(StudyAudit.study_id == study.id, StudyAudit.action == "study.photo_submitted")
        .limit(1)
    ):
        blockers.append("prior_upload")
    if control.records(session, study, control.REGISTERED):
        blockers.append("already_registered")
    consent = session.scalar(
        select(ConsentVersion)
        .where(ConsentVersion.study_id == study.id)
        .order_by(ConsentVersion.version.desc())
        .limit(1)
    )
    if consent is None:
        blockers.append("publish_consent")
    if study.partition == "holdout":
        try:
            user = control.custody(data, session, study)
        except DomainError:
            blockers.append("custodian_not_ready")
        else:
            if consent and not any(
                m.role == "custodian" and m.active and m.approved and m.consent_id == consent.id
                for m in data.memberships(session, study, user)
            ):
                blockers.append("custodian_needs_current_consent")
        try:
            control.gate(data.settings, study)
        except DomainError as exc:
            blockers.append(exc.detail)
    return Check(
        study.id,
        study.revision,
        consent.id if consent else None,
        study.custodian_id,
        tuple(blockers),
    )


def save_private(directory: Path, raw: bytes) -> None:
    """Create one private file in an explicit owner-mounted directory, never overwrite."""
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError("Unsafe output directory")
        handle = os.open(
            "plan.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd
        )
        try:
            with os.fdopen(handle, "wb") as target:
                target.write(raw)
                target.flush()
                os.fsync(target.fileno())
            os.fsync(fd)
        except BaseException:
            os.unlink("plan.json", dir_fd=fd)
            raise
    finally:
        os.close(fd)


def run(engine: Engine, settings: Settings, title: str, inputs: Inputs | None) -> dict[str, object]:
    if not settings.research_mode or settings.public_pilot or not settings.study_collection_enabled:
        raise ValueError("Private study research unavailable")
    data = Studies(sessionmaker(engine, expire_on_commit=False), settings)
    with data.sessions() as session:
        before = inspect_study(data, session, title)
    if inputs is None or before.blockers or before.study_id is None:
        return before.summary()
    plan = human.build_plan(
        engine,
        settings,
        before.study_id,
        inputs.candidate_seal_sha256,
        inputs.candidate_sha256,
        inputs.review_sha256,
        inputs.development_review_reference,
        inputs.subject_overlap_review_reference,
    )
    raw = plan.model_dump_json().encode()
    pin = hashlib.sha256(raw).hexdigest()
    if parse_plan(raw, pin) != plan:
        raise ValueError("Invalid serialized plan")
    runtime = human.prepare(plan, settings, engine, fixture=False)
    image = BytesIO()
    Image.new("RGB", (224, 224), (48, 96, 144)).save(image, format="PNG")
    prediction = runtime.predict([image.getvalue()])
    if prediction.shape != (1,) or not np.isfinite(prediction).all() or not 1 <= prediction[0] <= 7:
        raise ValueError("Generated readiness check failed")
    runtime.check_live()
    with data.sessions() as session:
        if inspect_study(data, session, title) != before:
            raise ValueError("Study changed during preparation")
    save_private(Path("/run/v12-plan"), raw)
    return {
        **before.summary(),
        "status": "prepared_for_custodian",
        "candidate_manifest_sha256": plan.candidate_manifest_sha256,
        "plan_sha256": pin,
        "candidate_valid_until": runtime.valid_until.isoformat(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--title", required=True)
    parser.add_argument("--prepare", action="store_true")
    args = parser.parse_args()
    engine = None
    try:
        inputs = None
        if args.prepare:
            raw = sys.stdin.buffer.read(8193)
            if len(raw) > 8192:
                raise ValueError("Oversize private input")
            inputs = Inputs.model_validate_json(raw)
        settings = Settings()
        engine = build_engine(settings)
        result = run(engine, settings, args.title, inputs)
        print(json.dumps(result, sort_keys=True, allow_nan=False))
        return 1 if args.prepare and result["status"] == "blocked" else 0
    except (DomainError, OSError, RuntimeError, ValueError, SQLAlchemyError) as exc:
        print(f"Private plan refused: {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
