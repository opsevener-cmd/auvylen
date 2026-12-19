"""Stripe Checkout Credit packs and purchases (test mode only)

Additive: credit_packs and credit_purchases. Webhook receipts reuse payment_events with
provider 'stripe'. The seeded packs are test-mode placeholders; their prices are not an
owner pricing decision and must be replaced by a later migration before live payments.
"""

from datetime import UTC, datetime
from uuid import UUID

import sqlalchemy as sa
from alembic import op

revision = "0018_stripe_credit_purchases"
down_revision = "0017_external_human_ratings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    packs = op.create_table(
        "credit_packs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("slug", sa.String(100), nullable=False, unique=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("credits", sa.Integer(), nullable=False),
        sa.Column("price_amount", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("credits > 0 AND price_amount > 0", name="ck_credit_pack_terms"),
    )
    op.create_table(
        "credit_purchases",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("public_purchase_id", sa.String(40), nullable=False, unique=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("pack_id", sa.Uuid(), sa.ForeignKey("credit_packs.id"), nullable=False),
        sa.Column("credits", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("provider", sa.String(30), nullable=False),
        sa.Column("provider_session_id", sa.String(255), nullable=True, unique=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column(
            "credit_transaction_id",
            sa.Uuid(),
            sa.ForeignKey("credit_transactions.id"),
            nullable=True,
            unique=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('CREATED','PENDING','PAID','EXPIRED','FAILED')",
            name="ck_credit_purchase_status",
        ),
        sa.CheckConstraint("credits > 0 AND amount > 0", name="ck_credit_purchase_terms"),
        sa.CheckConstraint(
            "(status = 'PAID') = (credit_transaction_id IS NOT NULL AND paid_at IS NOT NULL)",
            name="ck_credit_purchase_paid",
        ),
    )
    op.create_index("ix_credit_purchases_user_id", "credit_purchases", ["user_id"])
    created = datetime(2026, 12, 19, tzinfo=UTC)
    op.bulk_insert(
        packs,
        [
            {
                "id": UUID("6f1d2c3a-6a0e-4c55-9d43-2b8f6a1e0c10"),
                "slug": "credits-10-test",
                "name": "10 Credits (test mode)",
                "credits": 10,
                "price_amount": 199,
                "currency": "GBP",
                "active": True,
                "created_at": created,
            },
            {
                "id": UUID("0b7e5f84-3d29-4e61-a8c7-91d4e2f3b520"),
                "slug": "credits-30-test",
                "name": "30 Credits (test mode)",
                "credits": 30,
                "price_amount": 499,
                "currency": "GBP",
                "active": True,
                "created_at": created,
            },
        ],
    )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM credit_purchases")):
        raise RuntimeError("Credit purchases exist; keep schema and roll back only code")
    op.drop_index("ix_credit_purchases_user_id", table_name="credit_purchases")
    op.drop_table("credit_purchases")
    op.drop_table("credit_packs")
