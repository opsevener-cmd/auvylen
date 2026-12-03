"""Account erasure tombstone

Additive: users.erased_at. An erased account keeps its row (and its pseudonymous public ID)
because append-only Credit history, admin audit and consent evidence reference it; the
login identifier and password hash are replaced and the account can never sign in again.
"""

import sqlalchemy as sa
from alembic import op

revision = "0014_account_erasure"
down_revision = "0013_photo_check_quota"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("erased_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    connection = op.get_bind()
    if connection.scalar(sa.text("SELECT count(*) FROM users WHERE erased_at IS NOT NULL")):
        raise RuntimeError("Erased accounts exist; restore a verified backup for rollback")
    # Plain DROP COLUMN (PostgreSQL, SQLite >= 3.35). Batch mode would rebuild the users
    # table on SQLite and silently drop its Owner-guard triggers.
    op.execute("ALTER TABLE users DROP COLUMN erased_at")
