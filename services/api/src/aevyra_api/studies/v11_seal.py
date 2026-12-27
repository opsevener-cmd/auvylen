"""Private single-slot V1.1 or V1.2 seal with exact pins and a worker cleanup lease.

The caller supplies the actual live source authorization check. No HTTP or
consumer loading path. This directory is separate from the backed-up models
and uploads roots; a storage review must explicitly cover the derived data.
"""

import hashlib
import os
import stat
import struct
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from aevyra_inference import v11_candidate, v12_candidate
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter

FORMAT = "auvylen-v11-private-storage-review-v1"
V12_FORMAT = "auvylen-v12-private-storage-review-v1"
MAX_GRANT_BYTES = 16 * 1024
MAX_REVIEW_BYTES = 8 * 1024**2
MAX_CANDIDATE_BYTES = 2 * 1024**2
MAGIC = b"AUVYLEN-V11-PRIVATE-SEAL-V1\0"
V12_MAGIC = b"AUVYLEN-V12-PRIVATE-SEAL-V1\0"
HEADER = struct.Struct("<QIII")
RETAINED_FORMAT = "auvylen-v12-derived-retention-v1"
MAX_BYTES = len(MAGIC) + HEADER.size + MAX_GRANT_BYTES + MAX_REVIEW_BYTES + MAX_CANDIDATE_BYTES
FILENAME = "candidate.seal"
# Pre-retention workers delete unrecognized payloads at FILENAME.
RETAINED = "candidate.retained"
PENDING = "revocation.pending"
HEARTBEAT = "cleanup.ready"
LEASE_SECONDS = 120
RENEWAL_READY = "renewal.ready"
STAGING = "candidate.renewing"
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Reference = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]


class CommonGrant(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    scope: Literal["private_rbf_embeddings_and_review_retention"]
    candidate_sha256: Digest
    review_sha256: Digest
    source_revision: Annotated[int, Field(strict=True, ge=0)]
    valid_until: AwareDatetime
    storage_review_reference: Reference
    withdrawal_review_reference: Reference
    backup_excluded: Literal[True]


class StorageGrant(CommonGrant):
    format: Literal["auvylen-v11-private-storage-review-v1"]
    v1_head_sha256: Digest
    v1_vision_sha256: Digest


class HumanGrant(CommonGrant):
    format: Literal["auvylen-v12-private-storage-review-v1"]
    clip_vision_sha256: Digest


class RetainedGrant(CommonGrant):
    """Independent permission for the frozen head and its minimized verification data."""

    format: Literal["auvylen-v12-derived-retention-v1"]
    authorization_id: UUID  # Single use; the audit trail and revocation refer to it.
    clip_vision_sha256: Digest
    prior_seal_sha256: Digest
    prior_review_sha256: Digest
    permission_register_sha256: Digest
    subject_rights_reference: Reference
    rater_rights_reference: Reference
    encoder_rights_reference: Reference
    post_expiry_embeddings_and_fingerprints: Literal[True]
    private_evaluation_only: Literal[True]
    permission_until: AwareDatetime


Grant = StorageGrant | HumanGrant | RetainedGrant
HUMAN_GRANTS = (HumanGrant, RetainedGrant)
GRANTS: TypeAdapter[Grant] = TypeAdapter(Grant)


@dataclass(frozen=True)
class Sealed:
    raw: bytes
    grant: Grant
    review: bytes
    candidate: bytes
    created_at: datetime
    sha256: str


LiveCheck = Callable[[bytes, Grant], None]
Reconcile = Callable[[UUID | None], None]


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def parse_grant(raw: bytes, pin: str) -> Grant:
    if not raw or len(raw) > MAX_GRANT_BYTES or digest(raw) != pin:
        raise ValueError("Private storage review pin or size mismatch")
    grant = GRANTS.validate_json(raw)
    references = [grant.storage_review_reference, grant.withdrawal_review_reference]
    if isinstance(grant, RetainedGrant):
        if grant.valid_until > grant.permission_until:
            raise ValueError("Retention exceeds reviewed rights")
        references += [
            grant.subject_rights_reference,
            grant.rater_rights_reference,
            grant.encoder_rights_reference,
        ]
    for reference in references:
        if (
            any(ord(c) < 32 for c in reference)
            or reference.lower() in {"todo", "tbd", "placeholder", "unknown", "none", "null"}
            or "<" in reference
            or "[" in reference
        ):
            raise ValueError("Incomplete storage evidence reference")
    if grant.valid_until <= datetime.now(UTC):
        raise ValueError("Private storage review expired")
    return grant


def decode(raw: bytes) -> Sealed:
    offset = len(MAGIC) + HEADER.size
    if not raw.startswith((MAGIC, V12_MAGIC)) or not offset <= len(raw) <= MAX_BYTES:
        raise ValueError("Invalid private seal header")
    created, grant_size, review_size, candidate_size = HEADER.unpack_from(raw, len(MAGIC))
    if (
        not 0 < grant_size <= MAX_GRANT_BYTES
        or not 0 < review_size <= MAX_REVIEW_BYTES
        or not 0 < candidate_size <= MAX_CANDIDATE_BYTES
        or offset + grant_size + review_size + candidate_size != len(raw)
        or created > int(time.time())
    ):
        raise ValueError("Invalid private seal sizes or timestamp")
    grant_raw = raw[offset : offset + grant_size]
    grant = parse_grant(grant_raw, digest(grant_raw))
    review = raw[offset + grant_size : offset + grant_size + review_size]
    candidate = raw[offset + grant_size + review_size :]
    if digest(review) != grant.review_sha256:
        raise ValueError("Private seal roster digest mismatch")
    if isinstance(grant, HUMAN_GRANTS) != raw.startswith(V12_MAGIC):
        raise ValueError("Seal format differs from storage review")
    if isinstance(grant, HUMAN_GRANTS):
        v12_candidate.load(candidate, grant.candidate_sha256)
    else:
        v11_candidate.load(candidate, grant.candidate_sha256)
    created_at = datetime.fromtimestamp(created, UTC)
    if created_at >= grant.valid_until:
        raise ValueError("Private seal created outside review lifetime")
    return Sealed(raw, grant, review, candidate, created_at, digest(raw))


def encode(grant_raw: bytes, grant_pin: str, review: bytes, candidate: bytes) -> Sealed:
    grant = parse_grant(grant_raw, grant_pin)
    magic = V12_MAGIC if isinstance(grant, HUMAN_GRANTS) else MAGIC
    if not 0 < len(review) <= MAX_REVIEW_BYTES or not 0 < len(candidate) <= MAX_CANDIDATE_BYTES:
        raise ValueError("Private seal input exceeds limits")
    raw = magic + HEADER.pack(int(time.time()), len(grant_raw), len(review), len(candidate))
    return decode(raw + grant_raw + review + candidate)


class Store:
    """One immutable slot on a trusted Linux private volume, mode 0700/0600."""

    def __init__(self, root: Path, *, human_only: bool = False) -> None:
        self.root = root
        self.human_only = human_only

    def _decode(self, raw: bytes) -> Sealed:
        item = decode(raw)
        if isinstance(item.grant, HUMAN_GRANTS) != self.human_only:
            raise ValueError("Candidate belongs in a different private directory")
        return item

    @contextmanager
    def _locked(self) -> Iterator[int]:
        if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
            raise ValueError("Private candidate storage requires a Linux private volume")
        import fcntl

        if self.root.resolve() != self.root.absolute():
            raise ValueError("Private candidate directory cannot be a symlink")
        fd = os.open(self.root, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise ValueError("Private candidate directory must be owned by the operator UID")
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield fd
        finally:
            os.close(fd)

    @staticmethod
    def _exists(fd: int, name: str) -> bool:
        try:
            os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return False
        return True

    def _active(self, fd: int) -> str:
        if self.human_only:
            if self._exists(fd, PENDING):
                raise ValueError("Permission revocation pending")
            if self._exists(fd, RETAINED):
                return RETAINED
        return FILENAME

    def _read_item(self, fd: int, name: str) -> Sealed:
        item = self._decode(self._read(fd, name, MAX_BYTES)[0])
        if isinstance(item.grant, RetainedGrant) != (name == RETAINED):
            raise ValueError("Unexpected private candidate location")
        return item

    @staticmethod
    def _read(fd: int, name: str, maximum: int) -> tuple[bytes, os.stat_result]:
        handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(handle, "rb") as source:
            info = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1
                or info.st_size > maximum
            ):
                raise ValueError("Invalid private seal file permissions or size")
            payload = source.read(maximum + 1)
            if len(payload) > maximum:
                raise ValueError("Private seal file exceeds size limit")
            return payload, info

    @staticmethod
    def _delete(fd: int, name: str) -> bool:
        try:
            os.unlink(name, dir_fd=fd)
        except FileNotFoundError:
            return False
        os.fsync(fd)
        return True

    @staticmethod
    def _write(fd: int, name: str, payload: bytes) -> None:
        handle = os.open(
            name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd
        )
        try:
            with os.fdopen(handle, "wb") as target:
                target.write(payload)
                target.flush()
                os.fsync(target.fileno())
            os.fsync(fd)
        except BaseException:
            Store._delete(fd, name)
            raise

    @classmethod
    def _require_worker(cls, fd: int) -> None:
        try:
            _, info = cls._read(fd, HEARTBEAT, 0)
        except FileNotFoundError as exc:
            raise ValueError("Private candidate cleanup worker is not ready") from exc
        if not 0 <= time.time() - info.st_mtime < LEASE_SECONDS:
            raise ValueError("Private candidate cleanup worker lease expired")

    def require_ready(self) -> None:
        with self._locked() as fd:
            self._require_worker(fd)

    def seal(self, item: Sealed, *, check_live: LiveCheck) -> str:
        # Reparse even caller-created dataclasses; never trust an unchecked item.
        item = self._decode(item.raw)
        if isinstance(item.grant, RetainedGrant):
            raise ValueError("Derived retention requires a live predecessor")
        with self._locked() as fd:
            self._require_worker(fd)
            if self._active(fd) != FILENAME:
                raise FileExistsError("Private candidate already retained")
            check_live(item.review, item.grant)
            self._write(fd, FILENAME, item.raw)
            try:
                # Read back the exact bytes before returning the immutable pin.
                saved = self._decode(self._read(fd, FILENAME, MAX_BYTES)[0])
                if saved.sha256 != item.sha256:
                    raise ValueError("Saved private candidate differs from the approved seal")
                check_live(saved.review, saved.grant)
                if saved.grant.valid_until <= datetime.now(UTC):
                    raise ValueError("Private storage review expired")
                self._require_worker(fd)
            except BaseException:
                self._delete(fd, FILENAME)
                raise
            return saved.sha256

    @classmethod
    def _require_renewal_worker(cls, fd: int) -> None:
        cls._require_worker(fd)
        _, heartbeat = cls._read(fd, HEARTBEAT, 0)
        _, marker = cls._read(fd, RENEWAL_READY, 0)
        if (
            marker.st_mtime_ns < heartbeat.st_mtime_ns
            or not 0 <= time.time() - marker.st_mtime < LEASE_SECONDS
        ):
            raise ValueError("Worker lacks retention support")

    def renew(self, item: Sealed, *, check_live: LiveCheck, authorize: Callable[[], None]) -> str:
        """Replace only a live original V1.2 envelope, with byte-identical weights.

        ``authorize`` commits the audit event before the swap. If staging or the rename fails,
        the original stays in place and the next cleanup ends the unused authorization.
        """
        item = self._decode(item.raw)
        grant = item.grant
        if not self.human_only or not isinstance(grant, RetainedGrant):
            raise ValueError("Expected a V1.2 retention grant")
        with self._locked() as fd:
            self._require_renewal_worker(fd)
            if self._active(fd) != FILENAME:
                raise ValueError("Already retained")
            prior = self._read_item(fd, FILENAME)
            if (
                not isinstance(prior.grant, HumanGrant)
                or prior.sha256 != grant.prior_seal_sha256
                or prior.grant.review_sha256 != grant.prior_review_sha256
                or prior.grant.source_revision != grant.source_revision
                or prior.grant.clip_vision_sha256 != grant.clip_vision_sha256
                or prior.candidate != item.candidate
                or grant.valid_until <= prior.grant.valid_until
            ):
                raise ValueError("Predecessor or immutable candidate differs")
            check_live(prior.review, prior.grant)
            self._write(fd, STAGING, item.raw)
            try:
                if self._read(fd, STAGING, MAX_BYTES)[0] != item.raw:
                    raise ValueError("Staged bytes differ")
                authorize()
                check_live(item.review, grant)
                check_live(prior.review, prior.grant)
                self._require_renewal_worker(fd)
                if min(prior.grant.valid_until, grant.valid_until) <= datetime.now(UTC):
                    raise ValueError("Predecessor or retention expired")
                # Commit the new slot durably before retiring the source-bound file.
                # After a crash, purge finishes retiring the old file under this same lock.
                os.replace(STAGING, RETAINED, src_dir_fd=fd, dst_dir_fd=fd)
                os.fsync(fd)
                self._delete(fd, FILENAME)
            finally:
                self._delete(fd, STAGING)
            return item.sha256

    def open(self, pin: str, *, check_live: LiveCheck) -> Sealed:
        with self._locked() as fd:
            self._require_worker(fd)
            item = self._read_item(fd, self._active(fd))
            if isinstance(item.grant, RetainedGrant):
                self._require_renewal_worker(fd)
            if item.sha256 != pin:
                raise ValueError("Private seal pin mismatch")
            check_live(item.review, item.grant)
            if item.grant.valid_until <= datetime.now(UTC):
                raise ValueError("Private storage review expired")
            if isinstance(item.grant, RetainedGrant):
                self._require_renewal_worker(fd)
            else:
                self._require_worker(fd)
            return item

    def purge(
        self,
        *,
        check_live: LiveCheck,
        reconcile: Reconcile | None = None,
        finish_revoke: Callable[[], None] | None = None,
    ) -> bool:
        """Return whether invalid/expired bytes were deleted; refresh lease only on success.

        A transient database error propagates, expires the lease and refuses access.
        Missing or invalid source authorization raises ValueError and revokes the slot.
        ``reconcile`` records the end of every retention authorization except the one still
        in the slot; if it fails the lease is not refreshed and it is retried next time.
        """
        with self._locked() as fd:
            self._delete(fd, HEARTBEAT)
            if self.human_only:
                self._delete(fd, STAGING)
                self._delete(fd, RENEWAL_READY)
            kept: UUID | None = None
            deleted = False
            if self.human_only and self._exists(fd, PENDING):
                if finish_revoke is None:
                    raise ValueError("Missing revocation recovery")
                deleted = self._finish_revoke(fd, finish_revoke)
            name = self._active(fd)
            if name == RETAINED:
                # Never fall back to an old grant, including after an interrupted swap.
                self._delete(fd, FILENAME)
            if self._exists(fd, name):
                try:
                    item = self._read_item(fd, name)
                    check_live(item.review, item.grant)
                except ValueError:
                    deleted = self._delete(fd, name)
                else:
                    if isinstance(item.grant, RetainedGrant):
                        kept = item.grant.authorization_id
            if reconcile is not None:
                reconcile(kept)
            self._write(fd, HEARTBEAT, b"")
            if self.human_only:
                self._write(fd, RENEWAL_READY, b"")
            return deleted

    def _finish_revoke(self, fd: int, record: Callable[[], None]) -> bool:
        # Preserve the pending marker on any failure. Even restored bytes cannot
        # reopen the authorization before the worker retries the terminal event.
        try:
            record()
        finally:
            self._delete(fd, STAGING)
            removed = self._delete(fd, RETAINED)
            removed = self._delete(fd, FILENAME) or removed
        self._delete(fd, PENDING)
        return removed

    def revoke(self, *, record: Callable[[], None] | None = None) -> bool:
        """Serialize the terminal event and deletion with renewal and worker cleanup."""
        with self._locked() as fd:
            if not self.human_only:
                return self._delete(fd, FILENAME)
            if record is None:
                raise ValueError("V1.2 revocation requires audit closure")
            if not self._exists(fd, PENDING):
                self._write(fd, PENDING, b"")
            return self._finish_revoke(fd, record)
