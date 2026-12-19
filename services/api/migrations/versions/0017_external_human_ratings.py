"""Store external human ratings apart from study assignments and AI annotations."""

import sqlalchemy as sa
from alembic import op

revision = "0017_external_human_ratings"
down_revision = "0016_external_study_portraits"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "collection_external_human_ratings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("photo_id", sa.Uuid(), sa.ForeignKey("collection_photos.id"), nullable=False),
        sa.Column("rater_code", sa.String(80), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("scale", sa.String(7), nullable=False),
        sa.Column("review_reference", sa.String(80), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("photo_id", "rater_code", name="uq_collection_external_human_rater"),
    )
    trigger = (
        "CREATE TRIGGER erase_external_human_ratings "
        "AFTER UPDATE OF artifact_id ON collection_photos FOR EACH ROW "
        "WHEN (OLD.artifact_id IS NOT NULL AND NEW.artifact_id IS NULL) "
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "CREATE FUNCTION erase_external_human_ratings() RETURNS trigger "
            "LANGUAGE plpgsql AS $$ BEGIN "
            "DELETE FROM collection_external_human_ratings WHERE photo_id = OLD.id; "
            "RETURN NEW; END; $$"
        )
        op.execute(trigger + "EXECUTE FUNCTION erase_external_human_ratings()")
    else:
        op.execute(
            trigger
            + "BEGIN DELETE FROM collection_external_human_ratings WHERE photo_id = OLD.id; END"
        )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM collection_external_human_ratings")):
        raise RuntimeError("External human ratings exist; keep schema and roll back only code")
    op.execute(
        "DROP TRIGGER erase_external_human_ratings ON collection_photos"
        if op.get_bind().dialect.name == "postgresql"
        else "DROP TRIGGER erase_external_human_ratings"
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION erase_external_human_ratings()")
    op.drop_table("collection_external_human_ratings")
