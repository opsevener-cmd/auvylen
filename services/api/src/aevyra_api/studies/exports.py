"""Bounded, revocable DEVELOPMENT snapshots. Holdouts are never exportable here."""

import csv
import hashlib
import json
import math
import shutil
from datetime import timedelta
from io import BytesIO, StringIO
from pathlib import Path
from uuid import UUID, uuid4
from zipfile import ZIP_STORED, ZipFile

from aevyra_contracts.studies import STUDY_RATING_MAX, ExportView
from pydantic import JsonValue
from sqlalchemy import ColumnElement, ScalarSelect, select
from sqlalchemy.orm import Session

from aevyra_api.administration import audit
from aevyra_api.commercial.models import now
from aevyra_api.commercial.state import DomainError
from aevyra_api.credits.codes import aware
from aevyra_api.credits.models import User
from aevyra_api.entitlements import require_owner
from aevyra_api.studies.ai_annotations import require_ai_import
from aevyra_api.studies.external import eligible_external
from aevyra_api.studies.models import (
    AIAnnotation,
    Assignment,
    ConsentVersion,
    ExternalHumanRating,
    ExternalPortrait,
    Member,
    Person,
    Photo,
    Receipt,
    Study,
    StudyExport,
)
from aevyra_api.studies.service import Studies

MAX_EXPORT = 64 * 1024**2
LABEL_COLUMNS = ["image", "subject_id", *(f"votes_{k}" for k in range(1, STUDY_RATING_MAX + 1))]


def export_view(row: StudyExport) -> ExportView:
    return ExportView(
        id=row.id,
        status=row.status,
        sha256=row.sha256,
        images=row.images,
        subjects=row.subjects,
        expires_at=row.expires_at,
    )


def current_consent(study_id: UUID) -> ScalarSelect[UUID]:
    return (
        select(ConsentVersion.id)
        .where(ConsentVersion.study_id == study_id)
        .order_by(ConsentVersion.version.desc())
        .limit(1)
        .scalar_subquery()
    )


def open_account() -> ColumnElement[bool]:
    """The member's account is neither disabled nor erased."""
    return Member.person_id.in_(
        select(Person.id)
        .join(User, Person.user_id == User.id)
        .where(User.disabled_at.is_(None), User.erased_at.is_(None))
    )


def eligible(
    session: Session, study: Study, *, min_raters: int
) -> list[tuple[Photo, list[Assignment]]]:
    """Approved portraits with at least ``min_raters`` independent primary ratings."""
    if min_raters < 3:
        raise ValueError("At least three independent raters are required")
    member_rules: list[ColumnElement[bool]] = []
    photo_rules: list[ColumnElement[bool]] = []
    vote_rules: list[ColumnElement[bool]] = []
    if study.partition == "holdout":
        # The sealed evaluator accepts only the current consent version and open accounts.
        # Sealing must use the same rule: a seal is permanent, so one that the evaluator
        # would refuse can never be repaired.
        current = current_consent(study.id)
        member_rules = [Member.consent_id == current, open_account()]
        photo_rules = [Photo.consent_id == current]
        vote_rules = [Assignment.consent_id == current]
    photos = session.scalars(
        select(Photo)
        .join(Member, Photo.member_id == Member.id)
        .where(
            Photo.study_id == study.id,
            Photo.review == "APPROVED",
            Photo.expires_at > now(),
            Member.active.is_(True),
            Member.approved.is_(True),
            *member_rules,
            *photo_rules,
        )
        .order_by(Photo.id)
    )
    ratings = list(
        session.scalars(
            select(Assignment)
            .join(Member, Assignment.member_id == Member.id)
            .where(
                Assignment.study_id == study.id,
                Assignment.status == "SAVED",
                Assignment.repeat.is_(False),
                Assignment.score.is_not(None),
                Member.active.is_(True),
                Member.approved.is_(True),
                *member_rules,
                *vote_rules,
            )
            .order_by(Assignment.id)
        )
    )
    grouped: dict[UUID, list[Assignment]] = {}
    for rating in ratings:
        grouped.setdefault(rating.photo_id, []).append(rating)
    return [(p, grouped[p.id]) for p in photos if len(grouped.get(p.id, [])) >= min_raters]


def mixed_annotations(
    session: Session,
    rows: list[tuple[Photo, list[Assignment]]],
    external: list[tuple[Photo, ExternalPortrait]],
) -> bytes:
    ai_by_photo: dict[UUID, list[AIAnnotation]] = {}
    ids = [photo.id for photo, _ in [*rows, *external]]
    for annotation in session.scalars(
        select(AIAnnotation)
        .where(AIAnnotation.photo_id.in_(ids))
        .order_by(AIAnnotation.photo_id, AIAnnotation.rater_id)
    ):
        ai_by_photo.setdefault(annotation.photo_id, []).append(annotation)
    if not ai_by_photo:
        raise DomainError("study_ai_no_export_data", 409)

    member_ids = {photo.member_id for photo, _ in rows}
    member_ids.update(vote.member_id for _, votes in rows for vote in votes)
    person_ids = dict(
        session.execute(select(Member.id, Member.person_id).where(Member.id.in_(member_ids))).all()
    )
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "image",
            "subject_id",
            "source",
            "rater_id",
            "score",
            "model_version",
            "protocol_version",
            "review_reference",
            "imported_at",
            "source_type",
            "dataset",
        ]
    )

    def write_ai(photo_id: UUID, name: str, subject: UUID | str, kind: str, dataset: str) -> None:
        for annotation in ai_by_photo.get(photo_id, []):
            writer.writerow(
                [
                    name,
                    subject,
                    "ai",
                    annotation.rater_id,
                    annotation.score,
                    annotation.model_version,
                    annotation.protocol_version,
                    annotation.review_reference,
                    aware(annotation.imported_at).isoformat(),
                    kind,
                    dataset,
                ]
            )

    for photo, assignments in rows:
        assert photo.member_id is not None
        subject = person_ids[photo.member_id]
        name = f"images/{photo.id}.jpg"
        for assignment in assignments:
            writer.writerow(
                [
                    name,
                    subject,
                    "human",
                    person_ids[assignment.member_id],
                    assignment.score,
                    "",
                    "",
                    "",
                    "",
                    "participant",
                    "",
                ]
            )
        write_ai(photo.id, name, subject, "participant", "")
    for photo, source in external:
        write_ai(
            photo.id,
            f"external-images/{photo.id}.jpg",
            source.subject_id,
            "external_dataset",
            source.dataset,
        )
    return output.getvalue().encode()


def external_human_annotations(
    session: Session,
    rows: list[tuple[Photo, list[Assignment]]],
    external: list[tuple[Photo, ExternalPortrait]],
) -> bytes | None:
    paths = {photo.id: f"images/{photo.id}.jpg" for photo, _ in rows}
    paths.update({photo.id: f"external-images/{photo.id}.jpg" for photo, _ in external})
    annotations = list(
        session.scalars(
            select(ExternalHumanRating)
            .where(ExternalHumanRating.photo_id.in_(paths))
            .order_by(ExternalHumanRating.photo_id, ExternalHumanRating.rater_code)
        )
    )
    if not annotations:
        return None
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "photo_id",
            "image",
            "source",
            "rater_code",
            "score",
            "scale",
            "review_reference",
            "updated_at",
        ]
    )
    for row in annotations:
        writer.writerow(
            [
                row.photo_id,
                paths[row.photo_id],
                "external_human",
                row.rater_code,
                row.score,
                row.scale,
                row.review_reference,
                aware(row.updated_at).isoformat(),
            ]
        )
    return output.getvalue().encode()


class Exports:
    def __init__(self, data: Studies):
        self.data = data

    def create(
        self,
        user_id: UUID,
        study_id: UUID,
        token: str,
        key: UUID,
        *,
        include_adjusted: bool = False,
        include_ai: bool = False,
        include_external: bool = False,
        include_external_human: bool = True,
    ) -> ExportView:
        self.data.enabled()
        if include_ai:
            require_ai_import(self.data)
        artifact = None
        with self.data.sessions.begin() as session:
            user = self.data.lock_user(session, user_id)
            require_owner(user)
            self.data.fresh(session, user, token)
            study = self.data.study(session, study_id)
            if study.partition != "development":
                raise DomainError("study_holdout_not_exportable", 403)
            self.data.collection_open(study)
            if study.status != "CLOSED":
                raise DomainError("study_export_close_first", 409)
            previous = session.scalar(
                select(StudyExport).where(StudyExport.request_key == str(key))
            )
            if previous:
                if previous.study_id != study.id or previous.owner_id != user.id:
                    raise DomainError("study_request_conflict", 409)
                self.valid(previous, study)
                assert previous.artifact_id is not None
                stored = self.data.export_store().read(study.id, previous.artifact_id)
                if hashlib.sha256(stored).hexdigest() != previous.sha256:
                    raise DomainError("study_export_integrity", 503)
                with ZipFile(BytesIO(stored)) as archived:
                    names = archived.namelist()
                    manifest = json.loads(archived.read("manifest.json"))
                    if (
                        ("adjusted.csv" in names) != include_adjusted
                        or ("mixed-annotations.csv" in names) != include_ai
                        or ("external-portraits.json" in names) != include_external
                        or manifest.get("include_external_human", True) != include_external_human
                    ):
                        raise DomainError("study_request_conflict", 409)
                return export_view(previous)
            rows = eligible(session, study, min_raters=self.data.settings.study_export_min_raters)
            external = eligible_external(session, study.id) if include_external else []
            if include_external and not external:
                raise DomainError("study_external_no_export_data", 409)
            if not rows and (not external or include_adjusted):
                raise DomainError("study_no_eligible_data", 409)
            image_count = len(rows) + len(external)
            export_id = uuid4()
            bundle, subjects = self.bundle(
                session,
                study,
                rows,
                export_id,
                include_adjusted=include_adjusted,
                include_ai=include_ai,
                external=external,
                include_external_human=include_external_human,
            )
            artifact, digest = self.data.export_store().put(study.id, bundle)
            try:
                row = StudyExport(
                    id=export_id,
                    owner_id=user.id,
                    study_id=study.id,
                    request_key=str(key),
                    artifact_id=artifact,
                    sha256=digest,
                    revision=study.revision,
                    images=image_count,
                    subjects=subjects,
                    expires_at=now() + timedelta(hours=24),
                )
                session.add(row)
                session.flush()
                audit(
                    session,
                    user.id,
                    "study.export",
                    str(study.id),
                    details={
                        "export": str(export_id),
                        "images": image_count,
                        "subjects": subjects,
                        "revision": study.revision,
                        "include_ai": include_ai,
                        "include_external": include_external,
                        "include_external_human": include_external_human,
                    },
                )
                result = export_view(row)
            except Exception:
                self.data.export_store().delete(study.id, artifact)
                raise
        return result

    def valid(self, row: StudyExport, study: Study) -> None:
        self.data.collection_open(study)
        if (
            study.partition != "development"
            or row.status != "ACTIVE"
            or row.artifact_id is None
            or row.revision != study.revision
            or aware(row.expires_at) <= now()
        ):
            raise DomainError("study_export_revoked", 410)

    def owned(
        self, session: Session, user: User, study_id: UUID, export_id: UUID
    ) -> tuple[Study, StudyExport]:
        require_owner(user)
        study = self.data.study(session, study_id)
        if study.partition != "development":
            raise DomainError("study_holdout_not_exportable", 403)
        row = session.get(StudyExport, export_id)
        if row is None or row.study_id != study.id or row.owner_id != user.id:
            raise DomainError("study_not_found", 404)
        self.valid(row, study)
        return study, row

    def info(self, user_id: UUID, study_id: UUID, export_id: UUID) -> ExportView:
        self.data.enabled()
        with self.data.sessions() as session:
            user = session.get(User, user_id)
            assert user is not None
            _, row = self.owned(session, user, study_id, export_id)
            return export_view(row)

    def read(self, user_id: UUID, study_id: UUID, export_id: UUID) -> bytes:
        self.data.enabled()
        with self.data.sessions() as session:
            user = session.get(User, user_id)
            assert user is not None
            study, row = self.owned(session, user, study_id, export_id)
            assert row.artifact_id is not None
            bundle = self.data.export_store().read(study.id, row.artifact_id)
            if hashlib.sha256(bundle).hexdigest() != row.sha256:
                raise DomainError("study_export_integrity", 503)
            return bundle

    def bundle(
        self,
        session: Session,
        study: Study,
        rows: list[tuple[Photo, list[Assignment]]],
        export_id: UUID,
        *,
        include_adjusted: bool = False,
        include_ai: bool = False,
        external: list[tuple[Photo, ExternalPortrait]] | None = None,
        include_external_human: bool = True,
    ) -> tuple[bytes, int]:
        # numpy-backed; imported only when an export is built.
        from aevyra_inference.native_data import Collection, Rights
        from aevyra_inference.rating_quality import fit_rater_model, reliability

        external = external or []
        output = BytesIO()
        means, annotations, labels = StringIO(), StringIO(), StringIO()
        mw, aw, lw = csv.writer(means), csv.writer(annotations), csv.writer(labels)
        # labels.csv is the aesthetic trainer's input: real vote counts per category.
        lw.writerow(LABEL_COLUMNS)
        mw.writerow(["image", "subject_id", "rating", "rating_count", "rights_id", "cohort"])
        aw.writerow(["image", "subject_id", "rater_id", "rating", "rights_id", "cohort"])
        rights: dict[str, Rights] = {}
        grants: dict[str, dict[str, JsonValue]] = {}
        receipts: dict[str, dict[str, str]] = {}
        subjects: set[str] = set()
        hashes: dict[str, str] = {}
        votes: list[tuple[str, str, float]] = []
        label_rows: list[tuple[str, str, int, str]] = []
        private_images: dict[str, dict[str, str]] = {}
        with ZipFile(output, "w", compression=ZIP_STORED, allowZip64=False) as archive:
            for photo, ratings in rows:
                assert photo.member_id is not None and photo.consent_id is not None
                member = session.get(Member, photo.member_id)
                assert member is not None and photo.artifact_id is not None
                subject = str(member.person_id)
                subjects.add(subject)
                consent_ids = {photo.consent_id, *(a.consent_id for a in ratings)}
                versions = [session.get(ConsentVersion, key) for key in sorted(consent_ids)]
                assert all(v is not None for v in versions)
                digest = hashlib.sha256(
                    "".join(sorted(v.sha256 for v in versions if v)).encode()
                ).hexdigest()
                right = "consent-" + digest[:24]
                reference = f"consents.json#{right}"
                rights[right] = Rights(
                    image_license=reference,
                    annotation_license=reference,
                    subject_release=reference,
                    training_permission=reference,
                    derived_weight_permission=reference,
                    reviewer="Study staff verification and versioned electronic receipts",
                    adult_confirmed=True,
                    research_allowed=True,
                    commercial_allowed=False,
                )
                for version in versions:
                    assert version is not None
                    grants[version.sha256] = {
                        "study_id": str(study.id),
                        "partition": study.partition,
                        "fixture_only": study.fixture_only,
                        "retention_days": study.retention_days,
                        "version": version.version,
                        "text_en": version.text_en,
                        "text_zh": version.text_zh,
                        "rights_reference": version.rights_reference,
                        "contact_en": version.contact_en,
                        "contact_zh": version.contact_zh,
                    }
                grants_for = [(member, photo.consent_id)]
                for rating in ratings:
                    rater_member = session.get(Member, rating.member_id)
                    assert rater_member is not None
                    grants_for.append((rater_member, rating.consent_id))
                for accepted_member, consent_id in grants_for:
                    receipt = session.scalar(
                        select(Receipt).where(
                            Receipt.member_id == accepted_member.id,
                            Receipt.consent_id == consent_id,
                        )
                    )
                    version = session.get(ConsentVersion, consent_id)
                    if receipt is None or version is None:
                        raise DomainError("study_export_integrity", 503)
                    receipts[str(receipt.id)] = {
                        "person_ref": str(accepted_member.person_id),
                        "role": accepted_member.role,
                        "consent_sha256": version.sha256,
                        "accepted_at": aware(receipt.created_at).isoformat(),
                    }
                # Consent-id linkage is private inside the bundle, never account/login identifiers.
                grants[right] = {
                    "version_hashes": ",".join(sorted(v.sha256 for v in versions if v))
                }
                name = "images/" + str(photo.id) + ".jpg"
                # Metadata snapshot only: browsers never download the source portraits.
                assert photo.artifact_sha256 is not None
                private_images[name] = {
                    "photo_id": str(photo.id),
                    "sha256": photo.artifact_sha256,
                    "source_type": "participant",
                }
                counts = [0] * STUDY_RATING_MAX
                for a in ratings:
                    # The database allows a wider legacy range; never clip or rescale a vote.
                    if a.score is None or not 1 <= a.score <= STUDY_RATING_MAX:
                        raise DomainError("study_export_scale_mismatch", 409)
                    counts[a.score - 1] += 1
                lw.writerow([name, subject, *counts])
                score = sum(a.score for a in ratings if a.score is not None) / len(ratings)
                mw.writerow([name, subject, score, len(ratings), right, "not_reported"])
                label_rows.append((name, subject, len(ratings), right))
                for a in ratings:
                    rater = session.get(Member, a.member_id)
                    assert rater is not None and a.score is not None
                    votes.append((name, str(rater.person_id), float(a.score)))
                    aw.writerow(
                        [name, subject, str(rater.person_id), a.score, right, "not_reported"]
                    )
            candidate_files: dict[str, bytes] = {}
            if include_adjusted:
                model = fit_rater_model(votes)
                adjusted_labels = model.adjusted(1.0, float(STUDY_RATING_MAX))
                adjusted = StringIO()
                writer = csv.writer(adjusted)
                # Deliberately NOT a drop-in native training table: offsets used every
                # development label. Ordinary split evaluation must reject this candidate.
                writer.writerow(
                    [
                        "image",
                        "subject_id",
                        "rating",
                        "rating_count",
                        "rights_id",
                        "cohort",
                        "label_policy",
                    ]
                )
                for name, subject, count, right in label_rows:
                    writer.writerow(
                        [
                            name,
                            subject,
                            adjusted_labels[name],
                            count,
                            right,
                            "not_reported",
                            "full-development-fit-not-evaluation",
                        ]
                    )
                quality = {
                    "agreement": reliability(votes),
                    "rater_model": {
                        "method": "image-residualized-rater-ridge-mom-v2",
                        "status": model.status,
                        "rater_variance": model.rater_var,
                        "noise_variance": model.noise_var
                        if math.isfinite(model.noise_var)
                        else None,
                        "shrinkage": model.shrinkage,
                        "adjusted": model.status == "estimated",
                        "components": model.components,
                        "output_bounds": [1, STUDY_RATING_MAX],
                        "clipped_images": sum(
                            bool(v < 1 or v > STUDY_RATING_MAX)
                            for v in model.mean + model.image_effect
                        ),
                        "residual_dof": model.residual_dof,
                        "offsets": dict(
                            zip(model.raters, map(float, model.rater_offset), strict=True)
                        ),
                        "annotations_sha256": hashlib.sha256(
                            annotations.getvalue().encode()
                        ).hexdigest(),
                    },
                    "fit_scope": "all eligible development votes; exploratory labels only",
                    "default_training_labels": "means.csv",
                    "caution": (
                        "Not model accuracy, label intervals or population confidence bounds. "
                        "Rater offsets use all exported labels; fold-local fitting is required "
                        "before model-selection or held-out evaluation. Missingness/interaction "
                        "assumptions are unverified. Raw means remain the default."
                    ),
                }
                candidate_files = {
                    "adjusted.csv": adjusted.getvalue().encode(),
                    "reliability.json": json.dumps(
                        quality, sort_keys=True, allow_nan=False
                    ).encode(),
                }
            files: dict[str, bytes] = {}
            if rows:
                collection = Collection(
                    name="Auvylen consented development collection " + str(study.id),
                    rights=rights,
                    synthetic=study.fixture_only,
                    rating_max=STUDY_RATING_MAX,
                    encoder_rights_review=(
                        "Separate encoder review required; commercial use forbidden"
                    ),
                    annotator_population="Verified voluntary adult raters; repeats excluded",
                    rating_protocol_reference=f"study-export:{export_id}; 1–5, development only",
                )
                files = {
                    "labels.csv": labels.getvalue().encode(),
                    "means.csv": means.getvalue().encode(),
                    **candidate_files,
                    "annotations.csv": annotations.getvalue().encode(),
                    "collection.json": collection.model_dump_json(indent=2).encode(),
                    "consents.json": json.dumps(
                        grants, sort_keys=True, ensure_ascii=False
                    ).encode(),
                    "receipts.json": json.dumps(receipts, sort_keys=True).encode(),
                }
            if external:
                provenance = []
                external_labels = []
                for photo, source in external:
                    assert photo.artifact_sha256 is not None
                    image = f"external-images/{photo.id}.jpg"
                    private_images[image] = {
                        "photo_id": str(photo.id),
                        "sha256": photo.artifact_sha256,
                        "source_type": "external_dataset",
                        "rights_sha256": source.rights_sha256,
                    }
                    provenance.append(
                        {
                            "image": image,
                            "photo_id": str(photo.id),
                            "source_type": "external_dataset",
                            "import_batch_id": str(source.import_batch_id),
                            **{
                                name: getattr(source, name)
                                for name in (
                                    "filename",
                                    "dataset",
                                    "subject_id",
                                    "age",
                                    "sex",
                                    "source_url",
                                    "licence",
                                    "attribution",
                                    "consent_scope_status",
                                    "file_sha256",
                                    "review_reference",
                                    "rights_sha256",
                                )
                            },
                        }
                    )
                    external_labels.append(
                        {
                            "photo_id": str(photo.id),
                            "image": image,
                            "source": "external_label",
                            "labels": source.external_labels,
                        }
                    )
                files["external-portraits.json"] = json.dumps(
                    provenance, ensure_ascii=False
                ).encode()
                files["external-labels.json"] = json.dumps(
                    external_labels, ensure_ascii=False
                ).encode()
            if include_ai:
                files["mixed-annotations.csv"] = mixed_annotations(session, rows, external)
            human_annotations = (
                external_human_annotations(session, rows, external)
                if include_external_human
                else None
            )
            if human_annotations is not None:
                files["external-human-ratings.csv"] = human_annotations
            for name, payload in files.items():
                archive.writestr(name, payload)
                hashes[name] = hashlib.sha256(payload).hexdigest()
            manifest = {
                "format": "auvylen-study-export-v2",
                "partition": "development",
                "independent_external_holdout": False,
                "native_scale": [1, STUDY_RATING_MAX],
                "min_raters": min((len(r) for _, r in rows), default=None),
                "aesthetic_labels": "labels.csv" if rows else None,
                "fixture_only": study.fixture_only,
                "study_id": str(study.id),
                "export_id": str(export_id),
                "revision": study.revision,
                "sha256": hashes,
                "private_images": private_images,
                "include_adjusted": include_adjusted,
                "include_external_human": include_external_human,
                "default_training_labels": "means.csv" if rows else None,
                "deletion": "Recheck live status before every use; downloads cannot be recalled",
                "split_policy": (
                    "Internal splits are development diagnostics, not external holdouts"
                ),
            }
            if external:
                manifest["external_research"] = {
                    "portraits": "external-portraits.json",
                    "labels": "external-labels.json",
                }
            if include_ai:
                manifest["mixed_annotations"] = "mixed-annotations.csv"
            if human_annotations is not None:
                manifest["external_human_ratings"] = "external-human-ratings.csv"
            archive.writestr("manifest.json", json.dumps(manifest, sort_keys=True).encode())
        if output.tell() > MAX_EXPORT:
            raise DomainError("study_export_limit", 413)
        return output.getvalue(), len(subjects) + len(external)


def dataset_plan(
    manifest: dict[str, object],
    consents: dict[str, dict[str, object]],
    *,
    fixture: bool,
    reviewer: str | None,
    authorization_reference: str | None,
    commercial_consents: frozenset[str],
) -> dict[str, object]:
    """``plan.json`` for ``aesthetic_train`` (``DatasetEvidence``). Written by the operator CLI,
    never by the browser export, because it records the operator's own rights review.

    Commercial use is only recorded when the operator names every consent version in the
    export, each of which they confirmed grants commercial scoring use. A flag alone is not
    evidence: keep the review that justified it with the private study records.
    """
    from aevyra_inference.aesthetic_checkpoint import DatasetEvidence

    versions = {key for key, grant in consents.items() if "text_en" in grant}
    if commercial_consents and (fixture or commercial_consents != versions):
        raise ValueError("Commercial confirmation must name exactly the export's consent versions")
    if not fixture and not (reviewer and authorization_reference):
        raise ValueError("Real exports need --reviewer and an authorization reference")
    export_ref = f"study export {manifest['export_id']}"
    commercial = bool(commercial_consents)
    evidence = DatasetEvidence(
        name=f"Auvylen consented study {manifest['study_id']}",
        license=(
            "Auvylen participant consent, commercial scoring use confirmed by the operator"
            if commercial
            else "Auvylen participant consent; commercial scoring use not confirmed"
        ),
        terms_url=f"{export_ref}: consents.json",
        authorization_reference=authorization_reference or "fixture-only",
        reviewer=reviewer or "fixture-only",
        annotator_population=(
            "Staff-verified voluntary adult raters, independent of the pictured person; "
            f"at least {manifest['min_raters']} primary ratings per image; repeats excluded"
        ),
        adult_subjects_confirmed=True,
        rating_scale="five ordered categories, 1 (lowest) to 5 (highest)",
        commercial_use_permitted=commercial,
        synthetic=fixture,
        subject_consent_reference=f"{export_ref}: consents.json and receipts.json",
        # Staff checked each contributor's documented age outside the app before approval.
        adult_age_verification=None if fixture else "documented",
    )
    return evidence.model_dump(mode="json")


def materialize(
    data: Studies,
    export_id: UUID,
    destination: Path,
    *,
    reviewer: str | None = None,
    authorization_reference: str | None = None,
    commercial_consents: frozenset[str] = frozenset(),
) -> None:
    """Private operator handoff. Lock snapshot/revocation and copy verified images one at a time."""
    if destination.exists() or destination.is_symlink():
        raise ValueError("Use a new private directory")
    created = False
    try:
        with data.sessions.begin() as session:
            row = session.get(StudyExport, export_id)
            if row is None:
                raise ValueError("Export unavailable")
            user = session.get(User, row.owner_id)
            assert user is not None
            exports = Exports(data)
            data.enabled()
            study, row = exports.owned(session, user, row.study_id, export_id)  # FOR UPDATE study
            assert row.artifact_id is not None
            bundle = data.export_store().read(study.id, row.artifact_id)
            if hashlib.sha256(bundle).hexdigest() != row.sha256:
                raise ValueError("Export integrity failure")
            with ZipFile(BytesIO(bundle)) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                if (
                    manifest["format"] not in {"auvylen-study-export-v1", "auvylen-study-export-v2"}
                    or manifest["partition"] != "development"
                    or manifest["independent_external_holdout"]
                    or manifest["study_id"] != str(study.id)
                    or manifest["export_id"] != str(row.id)
                    or manifest["revision"] != study.revision
                ):
                    raise ValueError("Invalid development snapshot")
                if (
                    manifest["format"] == "auvylen-study-export-v2"
                    and len(manifest.get("private_images", {})) != row.images
                ):
                    raise ValueError("Incomplete private image inventory")
                if commercial_consents and (
                    manifest.get("external_research") or manifest.get("external_human_ratings")
                ):
                    raise ValueError(
                        "Use an export without external research portraits or human ratings"
                    )
                paths = [*manifest["sha256"], *manifest.get("private_images", {}), "manifest.json"]
                if any(Path(name).is_absolute() or ".." in Path(name).parts for name in paths):
                    raise ValueError("Invalid snapshot path")
                if len(set(paths)) != len(paths):
                    raise ValueError("Duplicate snapshot path")
                for name, digest in manifest["sha256"].items():
                    if hashlib.sha256(archive.read(name)).hexdigest() != digest:
                        raise ValueError("Export integrity failure")
                destination.mkdir(parents=True, mode=0o700)
                created = True

                def write(name: str, payload: bytes) -> None:
                    path = destination / name
                    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    with path.open("xb") as file:
                        path.chmod(0o600)
                        file.write(payload)

                for name in [*manifest["sha256"], "manifest.json"]:
                    write(name, archive.read(name))
                for name, ref in manifest.get("private_images", {}).items():
                    photo = session.get(Photo, UUID(ref["photo_id"]))
                    if (
                        photo is None
                        or photo.study_id != study.id
                        or photo.review != "APPROVED"
                        or photo.artifact_id is None
                        or aware(photo.expires_at) <= now()
                        or photo.artifact_sha256 != ref["sha256"]
                    ):
                        raise ValueError("Private image unavailable or changed")
                    if photo.source_type == "external_dataset":
                        source = session.get(ExternalPortrait, photo.id)
                        if (
                            source is None
                            or source.rights_sha256 != ref.get("rights_sha256")
                            or name != f"external-images/{photo.id}.jpg"
                            or ref.get("source_type") != "external_dataset"
                        ):
                            raise ValueError(
                                "External portrait rights record unavailable or changed"
                            )
                    else:
                        member = session.get(Member, photo.member_id) if photo.member_id else None
                        if (
                            member is None
                            or not member.active
                            or not member.approved
                            or not member.verification_reference
                            or name != f"images/{photo.id}.jpg"
                            or ref.get("source_type", "participant") != "participant"
                        ):
                            raise ValueError("Contributor no longer verified")
                    payload = data.store(study).read(study.id, photo.artifact_id)
                    if hashlib.sha256(payload).hexdigest() != ref["sha256"]:
                        raise ValueError("Private image integrity failure")
                    write(name, payload)
                if "labels.csv" in manifest["sha256"]:
                    plan = dataset_plan(
                        manifest,
                        json.loads(archive.read("consents.json")),
                        fixture=study.fixture_only,
                        reviewer=reviewer,
                        authorization_reference=authorization_reference
                        or data.settings.study_collection_review_reference,
                        commercial_consents=commercial_consents,
                    )
                    write("plan.json", json.dumps(plan, indent=2, sort_keys=True).encode())
                elif commercial_consents:
                    raise ValueError("This export predates aesthetic labels; create a new one")
                exports.valid(row, study)  # No expiry during materialization.
    except Exception:
        if created:
            shutil.rmtree(destination)
        raise


def prepare(
    export_id: UUID,
    destination: Path,
    *,
    reviewer: str | None = None,
    authorization_reference: str | None = None,
    commercial_consents: frozenset[str] = frozenset(),
) -> None:
    from aevyra_api.config import Settings
    from aevyra_api.database import DependencyChecks

    settings = Settings()
    checks = DependencyChecks(settings)
    try:
        materialize(
            Studies(checks.sessions, settings),
            export_id,
            destination,
            reviewer=reviewer,
            authorization_reference=authorization_reference,
            commercial_consents=commercial_consents,
        )
    finally:
        checks.close()


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser(
        description="Validate a development study export against live revocation status"
    )
    p.add_argument("--export-id", type=UUID, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--reviewer", help="Role of the person who reviewed rights (no names)")
    p.add_argument(
        "--authorization-reference",
        help="Opaque review reference; defaults to STUDY_COLLECTION_REVIEW_REFERENCE",
    )
    p.add_argument(
        "--commercial-consent-sha256",
        action="append",
        default=[],
        help="Repeat once per consent version you confirmed grants commercial scoring use",
    )
    args = p.parse_args()
    prepare(
        args.export_id,
        args.output,
        reviewer=args.reviewer,
        authorization_reference=args.authorization_reference,
        commercial_consents=frozenset(args.commercial_consent_sha256),
    )
