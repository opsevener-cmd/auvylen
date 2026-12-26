"""Private single-slot V1.1 seal with exact pins and a worker cleanup lease.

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

from aevyra_inference import v11_candidate
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

FORMAT = "auvylen-v11-private-storage-review-v1"
MAX_GRANT_BYTES = 16 * 1024
MAX_REVIEW_BYTES = 8 * 1024**2
MAX_CANDIDATE_BYTES = 2 * 1024**2
MAGIC = b"AUVYLEN-V11-PRIVATE-SEAL-V1\0"
HEADER = struct.Struct("<QIII")
MAX_BYTES = len(MAGIC) + HEADER.size + MAX_GRANT_BYTES + MAX_REVIEW_BYTES + MAX_CANDIDATE_BYTES
FILENAME = "candidate.seal"
HEARTBEAT = "cleanup.ready"
LEASE_SECONDS = 120
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Reference = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]


class StorageGrant(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    format: Literal["auvylen-v11-private-storage-review-v1"]
    scope: Literal["private_rbf_embeddings_and_review_retention"]
    candidate_sha256: Digest
    v1_head_sha256: Digest
    v1_vision_sha256: Digest
    review_sha256: Digest
    source_revision: Annotated[int, Field(strict=True, ge=0)]
    valid_until: AwareDatetime
    storage_review_reference: Reference
    withdrawal_review_reference: Reference
    backup_excluded: Literal[True]


@dataclass(frozen=True)
class Sealed:
    raw: bytes
    grant: StorageGrant
    review: bytes
    candidate: bytes
    created_at: datetime
    sha256: str


LiveCheck = Callable[[bytes, StorageGrant], None]


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def parse_grant(raw: bytes, pin: str) -> StorageGrant:
    if not raw or len(raw) > MAX_GRANT_BYTES or digest(raw) != pin:
        raise ValueError("Private storage review pin or size mismatch")
    grant = StorageGrant.model_validate_json(raw)
    for reference in (grant.storage_review_reference, grant.withdrawal_review_reference):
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
    if not raw.startswith(MAGIC) or not offset <= len(raw) <= MAX_BYTES:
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
    v11_candidate.load(candidate, grant.candidate_sha256)
    created_at = datetime.fromtimestamp(created, UTC)
    if created_at >= grant.valid_until:
        raise ValueError("Private seal created outside review lifetime")
    return Sealed(raw, grant, review, candidate, created_at, digest(raw))


def encode(grant_raw: bytes, grant_pin: str, review: bytes, candidate: bytes) -> Sealed:
    parse_grant(grant_raw, grant_pin)
    if not 0 < len(review) <= MAX_REVIEW_BYTES or not 0 < len(candidate) <= MAX_CANDIDATE_BYTES:
        raise ValueError("Private seal input exceeds limits")
    raw = MAGIC + HEADER.pack(int(time.time()), len(grant_raw), len(review), len(candidate))
    return decode(raw + grant_raw + review + candidate)


class Store:
    """One immutable slot on a trusted Linux private volume, mode 0700/0600."""

    def __init__(self, root: Path) -> None:
        self.root = root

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
        item = decode(item.raw)
        with self._locked() as fd:
            self._require_worker(fd)
            check_live(item.review, item.grant)
            self._write(fd, FILENAME, item.raw)
            try:
                # Read back the exact bytes before returning the immutable pin.
                saved = decode(self._read(fd, FILENAME, MAX_BYTES)[0])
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

    def open(self, pin: str, *, check_live: LiveCheck) -> Sealed:
        with self._locked() as fd:
            self._require_worker(fd)
            item = decode(self._read(fd, FILENAME, MAX_BYTES)[0])
            if item.sha256 != pin:
                raise ValueError("Private seal pin mismatch")
            check_live(item.review, item.grant)
            if item.grant.valid_until <= datetime.now(UTC):
                raise ValueError("Private storage review expired")
            self._require_worker(fd)
            return item

    def purge(self, *, check_live: LiveCheck) -> bool:
        """Return whether invalid/expired bytes were deleted; refresh lease only on success.

        A transient database error propagates, expires the lease and refuses access.
        Missing or invalid source authorization raises ValueError and revokes the slot.
        """
        with self._locked() as fd:
            self._delete(fd, HEARTBEAT)
            try:
                raw = self._read(fd, FILENAME, MAX_BYTES)[0]
            except FileNotFoundError:
                deleted = False
            except ValueError:
                deleted = self._delete(fd, FILENAME)
            else:
                try:
                    item = decode(raw)
                    check_live(item.review, item.grant)
                except ValueError:
                    deleted = self._delete(fd, FILENAME)
                else:
                    deleted = False
            self._write(fd, HEARTBEAT, b"")
            return deleted

    def revoke(self) -> bool:
        """Operator action for an offline permission withdrawal."""
        with self._locked() as fd:
            return self._delete(fd, FILENAME)
