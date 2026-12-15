"""Bounded ingestion of Owner-reviewed external research portraits."""

import csv
import hashlib
import json
import zlib
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import timedelta
from io import StringIO
from itertools import islice
from os import SEEK_END
from struct import unpack
from typing import BinaryIO
from uuid import UUID, uuid4
from zipfile import BadZipFile, LargeZipFile, ZipFile

from aevyra_contracts.external_study import (
    MAX_EXTERNAL_BATCH,
    MAX_EXTERNAL_MANIFEST,
    MAX_EXTERNAL_REQUEST,
    ExternalImportResult,
    ExternalImportReview,
    ExternalImportRowResult,
    ExternalPortraitRow,
)
from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from aevyra_api.commercial.models import now
from aevyra_api.commercial.state import DomainError
from aevyra_api.credits.codes import aware
from aevyra_api.entitlements import require_owner
from aevyra_api.preferences.images import MAX_UPLOAD_BYTES, decode_image_bytes
from aevyra_api.studies.models import ExternalPortrait, Photo, Study, StudyGarbage
from aevyra_api.studies.service import Studies

ReadFile = Callable[[str, int], bytes]


def filename(value: object) -> str | None:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 200
        or "\\" in value
        or any(not part or part in {".", ".."} for part in value.split("/"))
        or any(
            not char.isascii()
            or char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-/ "
            for char in value
        )
    ):
        return None
    return value


def _read(file: BinaryIO, limit: int) -> bytes:
    file.seek(0)
    contents = file.read(limit + 1)
    if len(contents) > limit:
        raise ValueError("file_too_large")
    return contents


def _check_zip_directory(archive: BinaryIO) -> None:
    # ZipFile eagerly parses and allocates its central directory. Bound that work
    # before constructing it. Batch limits do not require a ZIP64 archive.
    size = archive.seek(0, SEEK_END)
    archive.seek(max(0, size - (65535 + 22)))
    tail = archive.read()
    offset = tail.rfind(b"PK\x05\x06")
    if offset < 0 or len(tail) - offset < 22:
        raise ValueError("invalid_archive")
    _, disk, directory_disk, on_disk, total, directory_size, _, comment_size = unpack(
        "<4s4H2LH", tail[offset : offset + 22]
    )
    if (
        disk != 0
        or directory_disk != 0
        or on_disk != total
        or total > MAX_EXTERNAL_BATCH + 1
        or directory_size > MAX_EXTERNAL_MANIFEST
        or comment_size != len(tail) - offset - 22
    ):
        raise ValueError("invalid_archive")


@contextmanager
def package(
    pictures: Mapping[str, BinaryIO], archive: BinaryIO | None
) -> Iterator[tuple[set[str], ReadFile]]:
    if archive is None:
        yield set(pictures), lambda name, limit: _read(pictures[name], limit)
        return
    _check_zip_directory(archive)
    with ZipFile(archive) as zipped:
        entries = [entry for entry in zipped.infolist() if not entry.is_dir()]
        names = {entry.filename for entry in entries}
        if (
            len(entries) > MAX_EXTERNAL_BATCH + 1
            or len(names) != len(entries)
            or any(filename(name) is None for name in names)
            or sum(entry.file_size for entry in entries) > MAX_EXTERNAL_REQUEST
        ):
            raise ValueError("invalid_archive")

        def read(name: str, limit: int) -> bytes:
            entry = zipped.getinfo(name)
            if entry.file_size > limit:
                raise ValueError("file_too_large")
            with zipped.open(entry) as item:
                return item.read(limit + 1)

        yield names, read


def manifest_rows(name: str, manifest: bytes) -> list[dict[str, object]]:
    contents = manifest.decode("utf-8-sig")
    if name.lower().endswith(".csv"):
        reader = csv.DictReader(StringIO(contents, newline=""), strict=True)
        if (
            reader.fieldnames is None
            or set(reader.fieldnames) != set(ExternalPortraitRow.model_fields)
            or len(reader.fieldnames) != len(ExternalPortraitRow.model_fields)
        ):
            raise ValueError("invalid_manifest_columns")
        return list(islice(reader, MAX_EXTERNAL_BATCH + 1))
    if name.lower().endswith(".json"):
        rows = json.loads(contents)
        if isinstance(rows, list) and all(isinstance(row, dict) for row in rows):
            return rows
    raise ValueError("invalid_manifest")


def eligible_external(session: Session, study_id: UUID) -> list[tuple[Photo, ExternalPortrait]]:
    return [
        (photo, source)
        for photo, source in session.execute(
            select(Photo, ExternalPortrait)
            .join(ExternalPortrait, ExternalPortrait.photo_id == Photo.id)
            .where(
                Photo.study_id == study_id,
                Photo.source_type == "external_dataset",
                Photo.review == "APPROVED",
                Photo.artifact_id.is_not(None),
                Photo.expires_at > now(),
            )
            .order_by(ExternalPortrait.dataset_key, ExternalPortrait.subject_key)
        )
    ]


class ExternalImports:
    def __init__(self, data: Studies) -> None:
        self.data = data

    def _study(self, session: Session, user_id: UUID, study_id: UUID, token: str) -> Study:
        self.data.enabled()
        if not self.data.settings.study_external_import_enabled:
            raise DomainError("study_external_disabled", 503)
        user = self.data.lock_user(session, user_id)
        require_owner(user)
        self.data.fresh(session, user, token)
        study = self.data.study(session, study_id)
        if study.partition != "development" or study.status not in {"OPEN", "PAUSED", "CLOSED"}:
            raise DomainError("study_external_unavailable", 409)
        self.data.collection_open(study)
        # A fixture study's participant flag does not confer permission to import real people.
        if (
            self.data.settings.api_environment in {"staging", "production"}
            and not self.data.settings.study_real_collection_enabled
        ):
            raise DomainError("study_real_paused", 503)
        return study

    def authorize(self, user_id: UUID, study_id: UUID, token: str) -> None:
        with self.data.sessions() as session:
            self._study(session, user_id, study_id, token)

    def save(
        self,
        user_id: UUID,
        study_id: UUID,
        token: str,
        review: ExternalImportReview,
        pictures: Mapping[str, BinaryIO],
        archive: BinaryIO | None,
        manifest: tuple[str, BinaryIO] | None,
    ) -> ExternalImportResult:
        batch_id = uuid4()
        written: list[UUID] = []
        store = None
        try:
            with self.data.sessions.begin() as session:
                study = self._study(session, user_id, study_id, token)
                store = self.data.store(study)
                try:
                    with package(pictures, archive) as (names, read):
                        if manifest:
                            name, file = manifest
                            raw = _read(file, MAX_EXTERNAL_MANIFEST)
                        else:
                            candidates = names & {"manifest.csv", "manifest.json"}
                            if len(candidates) != 1:
                                raise ValueError("missing_or_ambiguous_manifest")
                            name = candidates.pop()
                            raw = read(name, MAX_EXTERNAL_MANIFEST)
                            names.remove(name)
                        rows = manifest_rows(name, raw)
                        if not 1 <= len(rows) <= MAX_EXTERNAL_BATCH:
                            raise ValueError("manifest_row_limit")
                        results = self._save_rows(
                            session, study, batch_id, review, rows, names, read, written
                        )
                except (
                    BadZipFile,
                    LargeZipFile,
                    UnicodeError,
                    csv.Error,
                    ValueError,
                    RecursionError,
                    zlib.error,
                ) as error:
                    # File/package errors before the row loop are recorded without input contents.
                    # Row processing handles its own validation errors.
                    if written:
                        raise
                    reason = str(error) if type(error) is ValueError else ""
                    if reason not in {
                        "invalid_archive",
                        "file_too_large",
                        "invalid_manifest_columns",
                        "invalid_manifest",
                        "missing_or_ambiguous_manifest",
                        "manifest_row_limit",
                    }:
                        reason = "invalid_package"
                    results = [
                        ExternalImportRowResult(
                            filename="manifest", status="rejected", reason=reason
                        )
                    ]
                counts = Counter(result.status for result in results)
                self.data.log(
                    session,
                    user_id,
                    study.id,
                    "study.external_import",
                    {
                        "importer": str(user_id),
                        "batch": str(batch_id),
                        "review_reference": review.review_reference,
                        "imported": counts["imported"],
                        "existing": counts["existing"],
                        "rejected": counts["rejected"],
                        "rejections": [
                            {"filename": result.filename, "reason": result.reason}
                            for result in results
                            if result.status == "rejected"
                        ],
                    },
                )
                if written:
                    self.data.invalidate(session, study, "external_import")
        except Exception:
            if store is not None:
                for artifact_id in written:
                    store.delete(study_id, artifact_id)
            raise
        return ExternalImportResult(
            batch_id=batch_id,
            imported=counts["imported"],
            existing=counts["existing"],
            rejected=counts["rejected"],
            rows=results,
        )

    def _save_rows(
        self,
        session: Session,
        study: Study,
        batch_id: UUID,
        review: ExternalImportReview,
        rows: list[dict[str, object]],
        names: set[str],
        read: ReadFile,
        written: list[UUID],
    ) -> list[ExternalImportRowResult]:
        self.data.collection_lock(session)
        occupied = (
            session.scalar(
                select(func.count()).select_from(Photo).where(Photo.artifact_id.is_not(None))
            )
            or 0
        )
        pending = (
            session.scalar(
                select(func.count())
                .select_from(StudyGarbage)
                .where(StudyGarbage.namespace.in_(["study-development", "study-holdout"]))
            )
            or 0
        )
        available = self.data.settings.study_max_photos - occupied - pending
        store = self.data.store(study)
        names_in_manifest = Counter(filename(row.get("filename")) for row in rows)
        results: list[ExternalImportRowResult] = []
        for index, fields in enumerate(rows, start=1):
            name = filename(fields.get("filename"))
            label = name or f"row {index}"
            try:
                if name is None or names_in_manifest[name] != 1:
                    raise ValueError("invalid_or_duplicate_filename")
                fields = dict(fields)
                if isinstance(fields.get("external_labels"), str):
                    fields["external_labels"] = json.loads(str(fields["external_labels"]))
                row = ExternalPortraitRow.model_validate(fields)
                if (
                    len(
                        json.dumps(
                            row.external_labels, ensure_ascii=False, allow_nan=False
                        ).encode()
                    )
                    > 8192
                ):
                    raise ValueError("external_labels_too_large")
                if name not in names:
                    raise ValueError("missing_image")
                contents = read(name, MAX_UPLOAD_BYTES)
                if hashlib.sha256(contents).hexdigest() != row.sha256:
                    raise ValueError("sha256_mismatch")
                dataset_key, subject_key = (
                    " ".join(row.dataset.casefold().split()),
                    row.subject_id.casefold(),
                )
                existing = list(
                    session.execute(
                        select(Photo, ExternalPortrait)
                        .join(ExternalPortrait, ExternalPortrait.photo_id == Photo.id)
                        .where(
                            or_(
                                ExternalPortrait.file_sha256 == row.sha256,
                                (ExternalPortrait.dataset_key == dataset_key)
                                & (ExternalPortrait.subject_key == subject_key),
                            )
                        )
                    )
                )
                if existing:
                    if len(existing) == 1:
                        photo, source = existing[0]
                        if (
                            photo.study_id == study.id
                            and photo.review == "APPROVED"
                            and photo.artifact_id is not None
                            and aware(photo.expires_at) > now()
                            and source.file_sha256 == row.sha256
                            and source.dataset_key == dataset_key
                            and source.subject_key == subject_key
                        ):
                            results.append(
                                ExternalImportRowResult(
                                    filename=name,
                                    status="existing",
                                    photo_id=photo.id,
                                )
                            )
                            continue
                    raise ValueError("duplicate_source_conflict")
                if available <= len(written):
                    raise ValueError("study_photo_limit")
                if not contents.startswith(b"\xff\xd8\xff"):
                    raise ValueError("jpeg_required")
                decoded = decode_image_bytes(contents)
                if min(decoded.width, decoded.height) < 224:
                    raise ValueError("image_too_small")
                if session.scalar(select(Photo.id).where(Photo.sha256 == decoded.content_hash)):
                    raise ValueError("duplicate_image")
            except (BadZipFile, RuntimeError, NotImplementedError, OSError, zlib.error):
                reason = "invalid_archive_entry"
            except (ValidationError, json.JSONDecodeError, RecursionError):
                reason = "invalid_manifest_row"
            except DomainError:
                reason = "invalid_image"
            except ValueError as error:
                reason = str(error)
                if reason not in {
                    "invalid_or_duplicate_filename",
                    "external_labels_too_large",
                    "missing_image",
                    "file_too_large",
                    "sha256_mismatch",
                    "duplicate_source_conflict",
                    "study_photo_limit",
                    "jpeg_required",
                    "image_too_small",
                    "duplicate_image",
                }:
                    reason = "invalid_manifest_row"
            else:
                artifact_id, digest = store.put(study.id, decoded.image)
                written.append(artifact_id)
                photo_id = uuid4()
                session.add(
                    Photo(
                        id=photo_id,
                        study_id=study.id,
                        source_type="external_dataset",
                        request_key=str(photo_id),
                        artifact_id=artifact_id,
                        sha256=decoded.content_hash,
                        artifact_sha256=digest,
                        review="APPROVED",
                        pose="other",
                        lighting="other",
                        expires_at=now() + timedelta(days=study.retention_days),
                    )
                )
                session.flush()
                source_fields = row.model_dump(mode="json", exclude={"sha256", "external_labels"})
                rights_sha256 = hashlib.sha256(
                    json.dumps(
                        {
                            **source_fields,
                            "file_sha256": row.sha256,
                            "review_reference": review.review_reference,
                            "batch": str(batch_id),
                        },
                        sort_keys=True,
                    ).encode()
                ).hexdigest()
                session.add(
                    ExternalPortrait(
                        photo_id=photo_id,
                        import_batch_id=batch_id,
                        dataset_key=dataset_key,
                        subject_key=subject_key,
                        file_sha256=row.sha256,
                        **source_fields,
                        review_reference=review.review_reference,
                        rights_sha256=rights_sha256,
                        external_labels=row.external_labels,
                    )
                )
                results.append(
                    ExternalImportRowResult(
                        filename=name,
                        status="imported",
                        photo_id=photo_id,
                    )
                )
                continue
            results.append(
                ExternalImportRowResult(filename=label, status="rejected", reason=reason)
            )
        results.extend(
            ExternalImportRowResult(filename=name, status="rejected", reason="unlisted_file")
            for name in sorted(names - names_in_manifest.keys())
        )
        return results
