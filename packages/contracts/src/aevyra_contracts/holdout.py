"""Opaque, authenticated custody commitments. No images or scores on these routes."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Reference = Annotated[str, Field(min_length=3, max_length=200)]


class HoldoutPlanPin(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    idempotency_key: UUID
    plan_sha256: Digest
    candidate_manifest_sha256: Digest


class HoldoutApproval(HoldoutPlanPin):
    seal_sha256: Digest
    consent_sha256: Digest
    consent_review_reference: Reference
    independence_review_reference: Reference
    valid_until: AwareDatetime
    reviewed_evaluation_only: Literal[True]
