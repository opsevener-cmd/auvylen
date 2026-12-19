from datetime import datetime
from uuid import UUID, uuid4

from pydantic import JsonValue
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from aevyra_api.commercial.models import Timestamped, now
from aevyra_api.database import Base


class User(Timestamped, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('user','owner')", name="ck_user_role"),
        CheckConstraint("role != 'owner' OR login_identifier = 'owner_god'", name="ck_owner_login"),
        Index(
            "uq_users_single_owner",
            "role",
            unique=True,
            postgresql_where=text("role = 'owner'"),
            sqlite_where=text("role = 'owner'"),
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    public_user_id: Mapped[str] = mapped_column(String(40), unique=True)
    login_identifier: Mapped[str] = mapped_column(String(120), unique=True)
    role: Mapped[str] = mapped_column(String(16), default="user", server_default="user")
    password_hash: Mapped[str] = mapped_column(String(255))
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set once by account erasure; the row stays as a pseudonymous tombstone.
    erased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AccountSession(Base):
    __tablename__ = "sessions"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Wallet(Timestamped, Base):
    __tablename__ = "wallets"
    __table_args__ = (CheckConstraint("cached_balance >= 0", name="ck_wallet_nonnegative"),)
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), unique=True)
    cached_balance: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")


class CreditTransaction(Base):
    __tablename__ = "credit_transactions"
    __table_args__ = (
        UniqueConstraint("wallet_id", "idempotency_key", name="uq_credit_idempotency"),
        CheckConstraint("amount <> 0 AND balance_after >= 0", name="ck_credit_amount"),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    wallet_id: Mapped[UUID] = mapped_column(ForeignKey("wallets.id"), index=True)
    amount: Mapped[int] = mapped_column(BigInteger)
    transaction_type: Mapped[str] = mapped_column(String(40))
    reference_type: Mapped[str] = mapped_column(String(40))
    reference_id: Mapped[str] = mapped_column(String(80))
    idempotency_key: Mapped[str] = mapped_column(String(160))
    balance_after: Mapped[int] = mapped_column(BigInteger)
    transaction_metadata: Mapped[dict[str, JsonValue]] = mapped_column("metadata", JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class RedemptionBatch(Base):
    __tablename__ = "redemption_batches"
    __table_args__ = (
        CheckConstraint("credits_per_code > 0 AND quantity > 0", name="ck_batch_quantity"),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    public_batch_id: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    channel: Mapped[str] = mapped_column(String(64))
    sku: Mapped[str] = mapped_column(String(100))
    credits_per_code: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    batch_metadata: Mapped[dict[str, JsonValue]] = mapped_column("metadata", JSON, default=dict)


class RedemptionCode(Base):
    __tablename__ = "redemption_codes"
    __table_args__ = (
        CheckConstraint("status IN ('AVAILABLE','REDEEMED')", name="ck_redemption_code_status"),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("redemption_batches.id"), index=True)
    lookup_digest: Mapped[str] = mapped_column(String(64), unique=True)
    masked_suffix: Mapped[str] = mapped_column(String(4))
    status: Mapped[str] = mapped_column(String(20), default="AVAILABLE")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    code_metadata: Mapped[dict[str, JsonValue]] = mapped_column("metadata", JSON, default=dict)


class Redemption(Base):
    __tablename__ = "redemptions"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    redemption_code_id: Mapped[UUID] = mapped_column(ForeignKey("redemption_codes.id"), unique=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    wallet_id: Mapped[UUID] = mapped_column(ForeignKey("wallets.id"))
    credit_transaction_id: Mapped[UUID] = mapped_column(
        ForeignKey("credit_transactions.id"), unique=True
    )
    redeemed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    source_metadata: Mapped[dict[str, JsonValue]] = mapped_column(JSON)


class CreditPack(Base):
    """A server-side Credit pack. Price and Credits come only from this record."""

    __tablename__ = "credit_packs"
    __table_args__ = (
        CheckConstraint("credits > 0 AND price_amount > 0", name="ck_credit_pack_terms"),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    slug: Mapped[str] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    credits: Mapped[int] = mapped_column(Integer)
    price_amount: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CreditPurchase(Base):
    """One Stripe Checkout Session for one pack. Terms are copied from the pack at start."""

    __tablename__ = "credit_purchases"
    __table_args__ = (
        CheckConstraint(
            "status IN ('CREATED','PENDING','PAID','EXPIRED','FAILED')",
            name="ck_credit_purchase_status",
        ),
        CheckConstraint("credits > 0 AND amount > 0", name="ck_credit_purchase_terms"),
        CheckConstraint(
            "(status = 'PAID') = (credit_transaction_id IS NOT NULL AND paid_at IS NOT NULL)",
            name="ck_credit_purchase_paid",
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    public_purchase_id: Mapped[str] = mapped_column(String(40), unique=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    pack_id: Mapped[UUID] = mapped_column(ForeignKey("credit_packs.id"))
    credits: Mapped[int] = mapped_column(Integer)
    amount: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    provider: Mapped[str] = mapped_column(String(30))
    provider_session_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="CREATED")
    credit_transaction_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("credit_transactions.id"), unique=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
