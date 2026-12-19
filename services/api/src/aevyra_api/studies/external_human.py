"""Private, independently sourced human annotations; never study assignments."""

from typing import Literal
from uuid import UUID

from aevyra_contracts.studies import (
    StudyExternalHumanImport,
    StudyExternalHumanImportView,
    StudyExternalHumanRating,
    StudyExternalHumanRejection,
)
from pydantic import ValidationError
from sqlalchemy import select

from aevyra_api.commercial.models import now
from aevyra_api.entitlements import require_owner
from aevyra_api.studies.ai_annotations import AIImports, require_ai_import
from aevyra_api.studies.models import ExternalHumanRating
from aevyra_api.studies.service import Studies

MAX_EXTERNAL_HUMAN_BYTES = 256 * 1024


class ExternalHumanImports:
    def __init__(self, data: Studies) -> None:
        self.data = data

    def save(
        self, user_id: UUID, study_id: UUID, token: str, body: StudyExternalHumanImport
    ) -> StudyExternalHumanImportView:
        # Share the existing private annotation portal and its eligibility checks.
        require_ai_import(self.data)
        with self.data.sessions.begin() as session:
            user = self.data.lock_user(session, user_id)
            require_owner(user)
            self.data.fresh(session, user, token)
            portal = AIImports(self.data)
            study = portal._study(session, study_id)
            valid: list[tuple[int, StudyExternalHumanRating]] = []
            rejections: list[StudyExternalHumanRejection] = []
            for index, raw_row in enumerate(body.ratings, 1):
                try:
                    valid.append((index, StudyExternalHumanRating.model_validate(raw_row)))
                except ValidationError as exc:
                    reason: Literal[
                        "invalid_row",
                        "invalid_photo_id",
                        "invalid_rater_code",
                        "invalid_score",
                        "invalid_scale",
                    ] = "invalid_row"
                    location = exc.errors(include_input=False)[0]["loc"]
                    if location == ("photo_id",):
                        reason = "invalid_photo_id"
                    elif location == ("rater_code",):
                        reason = "invalid_rater_code"
                    elif location == ("scale",):
                        reason = "invalid_scale"
                    elif location == ("score",) or not location and isinstance(raw_row, dict):
                        reason = "invalid_score"
                    rejections.append(StudyExternalHumanRejection(row=index, reason=reason))
            ids = {row.photo_id for _, row in valid}
            photos = portal._photos(session, study, ids)
            stored = {
                (row.photo_id, row.rater_code): row
                for row in session.scalars(
                    select(ExternalHumanRating).where(ExternalHumanRating.photo_id.in_(ids))
                )
            }
            seen: set[tuple[UUID, str]] = set()
            imported = updated = 0
            pending: list[ExternalHumanRating] = []
            edits: list[tuple[ExternalHumanRating, dict[str, object]]] = []
            for index, row in valid:
                pair = (row.photo_id, row.rater_code)
                if row.photo_id not in photos:
                    rejections.append(
                        StudyExternalHumanRejection(row=index, reason="photo_unavailable")
                    )
                    continue
                if pair in seen:
                    rejections.append(
                        StudyExternalHumanRejection(row=index, reason="duplicate_row")
                    )
                    continue
                seen.add(pair)
                fields = {**row.model_dump(), "review_reference": body.review_reference}
                saved = stored.get(pair)
                if saved is None:
                    pending.append(ExternalHumanRating(**fields))
                    imported += 1
                else:
                    updated += 1
                    if any(getattr(saved, field) != value for field, value in fields.items()):
                        edits.append((saved, fields))
            result = StudyExternalHumanImportView(
                imported=imported,
                updated=updated,
                rejected=len(rejections),
                rejections=sorted(rejections, key=lambda row: row.row),
            )
            # Audit only opaque provenance and counts, never the submitted rating payload.
            previous = self.data.recorded(
                session,
                user,
                body.idempotency_key,
                "study.external_human_import",
                {"study": str(study.id), **body.model_dump(mode="json")},
                {
                    "study": str(study.id),
                    "review_reference": body.review_reference,
                    "rights_confirmed": True,
                    "independent_adult_humans_confirmed": True,
                    "result": result.model_dump(mode="json"),
                },
            )
            if previous is not None:
                # No writes on exact request replay, including after intervening edits.
                return StudyExternalHumanImportView.model_validate(previous.details["result"])
            session.add_all(pending)
            for saved, fields in edits:
                for field, value in fields.items():
                    setattr(saved, field, value)
                saved.updated_at = now()
            self.data.log(
                session,
                user.id,
                study.id,
                "study.external_human_import",
                {"imported": imported, "updated": updated, "rejected": len(rejections)},
            )
            if pending or edits:
                self.data.invalidate(session, study, "external_human_import")
            return result
