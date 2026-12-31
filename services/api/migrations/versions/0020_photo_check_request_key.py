"""Photo check request keys: a repeated request returns its result instead of a second charge

Additive: one nullable column and its unique constraint. Existing rows keep NULL, and older
code ignores the column.
"""

import sqlalchemy as sa
from alembic import op

revision = "0020_photo_check_request_key"
down_revision = "0019_holdout_expiry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("photo_check_analyses") as batch:
        batch.add_column(sa.Column("request_key", sa.String(length=64), nullable=True))
        batch.create_unique_constraint("uq_photo_check_request_key", ["request_key"])


def downgrade() -> None:
    with op.batch_alter_table("photo_check_analyses") as batch:
        batch.drop_constraint("uq_photo_check_request_key", type_="unique")
        batch.drop_column("request_key")
