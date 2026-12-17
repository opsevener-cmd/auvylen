"""Owner-operated imports of AI annotations for existing development photographs."""

from collections import Counter
from uuid import UUID

from aevyra_contracts.studies import StudyAIImport, StudyAIImportView, StudyAIPhoto
from sqlalchemy import select
from sqlalchemy.orm import Session

from aevyra_api.commercial.models import now
from aevyra_api.commercial.state import DomainError
from aevyra_api.entitlements import require_owner
from aevyra_api.studies.external import eligible_external
from aevyra_api.studies.models import AIAnnotation, ConsentVersion, Member, Photo, Receipt, Study
from aevyra_api.studies.service import Studies

MAX_AI_IMPORT_BYTES = 192 * 1024
MAX_AI_ANNOTATIONS_PER_PHOTO = 30


def require_ai_import(data: Studies) -> None:
    data.enabled()
    if not data.settings.study_ai_import_enabled:
        raise DomainError("study_ai_disabled", 503)


class AIImports:
    def __init__(self, data: Studies) -> None:
        self.data = data

    def _study(self, session: Session, study_id: UUID) -> Study:
        study = self.data.study(session, study_id)
        if study.partition != "development":
            raise DomainError("study_holdout_not_exportable", 403)
        self.data.collection_open(study)
        if study.status not in {"OPEN", "PAUSED", "CLOSED"}:
            raise DomainError("study_ai_unavailable", 409)
        return study

    def _photos(
        self, session: Session, study: Study, photo_ids: set[UUID] | None = None
    ) -> dict[UUID, StudyAIPhoto]:
        accepted = (
            select(Receipt.id)
            .where(Receipt.member_id == Member.id, Receipt.consent_id == Photo.consent_id)
            .exists()
        )
        statement = (
            select(Photo.id, ConsentVersion.sha256)
            .join(Member, Photo.member_id == Member.id)
            .join(ConsentVersion, Photo.consent_id == ConsentVersion.id)
            .where(
                Photo.study_id == study.id,
                Photo.review == "APPROVED",
                Photo.artifact_id.is_not(None),
                Photo.expires_at > now(),
                Member.role == "contributor",
                Member.active.is_(True),
                Member.approved.is_(True),
                accepted,
            )
            .order_by(Photo.id)
        )
        if photo_ids is not None:
            statement = statement.where(Photo.id.in_(photo_ids))
        photos = {
            photo_id: StudyAIPhoto(photo_id=photo_id, consent_sha256=digest)
            for photo_id, digest in session.execute(statement)
        }
        for photo, source in eligible_external(session, study.id):
            if photo_ids is None or photo.id in photo_ids:
                photos[photo.id] = StudyAIPhoto(
                    photo_id=photo.id,
                    external_rights_sha256=source.rights_sha256,
                    dataset=source.dataset,
                    subject_id=source.subject_id,
                )
        return photos

    def inventory(self, user_id: UUID, study_id: UUID, token: str) -> list[StudyAIPhoto]:
        require_ai_import(self.data)
        with self.data.sessions() as session:
            user = self.data.lock_user(session, user_id)
            require_owner(user)
            self.data.fresh(session, user, token)
            study = self._study(session, study_id)
            return list(self._photos(session, study).values())

    def save(
        self, user_id: UUID, study_id: UUID, token: str, body: StudyAIImport
    ) -> StudyAIImportView:
        require_ai_import(self.data)
        photo_ids = {row.photo_id for row in body.annotations}
        keys = {(row.photo_id, row.rater_id) for row in body.annotations}
        if len(keys) != len(body.annotations):
            raise DomainError("study_ai_duplicate_row", 422)

        # Match the existing study lock order so imports serialize with removal and exports.
        with self.data.sessions.begin() as session:
            user = self.data.lock_user(session, user_id)
            require_owner(user)
            self.data.fresh(session, user, token)
            study = self._study(session, study_id)
            photos = self._photos(session, study, photo_ids)
            if photos.keys() != photo_ids:
                raise DomainError("study_ai_photo_unavailable", 409)
            for photo in photos.values():
                if (
                    photo.consent_sha256
                    and photo.consent_sha256 not in body.reviewed_consent_sha256
                ):
                    raise DomainError("study_ai_consent_required", 409)
                if (
                    photo.external_rights_sha256
                    and photo.external_rights_sha256 not in body.reviewed_external_rights_sha256
                ):
                    raise DomainError("study_ai_external_rights_required", 409)

            stored = {
                (row.photo_id, row.rater_id): row
                for row in session.scalars(
                    select(AIAnnotation).where(AIAnnotation.photo_id.in_(photo_ids))
                )
            }
            counts = Counter(photo_id for photo_id, _ in stored)
            pending = []
            for annotation in body.annotations:
                saved = stored.get((annotation.photo_id, annotation.rater_id))
                fields = {**annotation.model_dump(), "review_reference": body.review_reference}
                if saved:
                    if any(getattr(saved, key) != value for key, value in fields.items()):
                        raise DomainError("study_ai_rating_conflict", 409)
                    continue
                counts[annotation.photo_id] += 1
                if counts[annotation.photo_id] > MAX_AI_ANNOTATIONS_PER_PHOTO:
                    raise DomainError("study_limit", 409)
                pending.append(AIAnnotation(**fields))
            result = StudyAIImportView(accepted=len(body.annotations), added=len(pending))
            # Replays return the same batch receipt while all targeted photos remain eligible.
            audit_body = body.model_dump(mode="json")
            if not body.reviewed_external_rights_sha256:
                audit_body.pop("reviewed_external_rights_sha256")
            previous = self.data.recorded(
                session,
                user,
                body.idempotency_key,
                "study.ai_import",
                {"study": str(study.id), **audit_body},
                {
                    "study": str(study.id),
                    "review_reference": body.review_reference,
                    "accepted": result.accepted,
                    "added": result.added,
                },
            )
            if previous is not None:
                return StudyAIImportView.model_validate(
                    {key: previous.details[key] for key in ("accepted", "added")}
                )
            session.add_all(pending)
            if pending:
                self.data.invalidate(session, study, "ai_import")
            return result
