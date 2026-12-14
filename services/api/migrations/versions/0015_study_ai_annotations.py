"""Store AI study annotations with explicit provenance."""

import sqlalchemy as sa
from alembic import op

revision = "0015_study_ai_annotations"
down_revision = "0014_account_erasure"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "collection_ai_annotations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("photo_id", sa.Uuid(), sa.ForeignKey("collection_photos.id"), nullable=False),
        sa.Column("rater_id", sa.String(80), nullable=False),
        sa.Column("model_version", sa.String(80), nullable=False),
        sa.Column("protocol_version", sa.String(80), nullable=False),
        sa.Column("review_reference", sa.String(80), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("photo_id", "rater_id", name="uq_collection_ai_photo_rater"),
        sa.CheckConstraint("score BETWEEN 1 AND 5", name="ck_collection_ai_score"),
    )
    # Earlier releases still erase photos after a code rollback. Follow that same
    # tombstone transition so withdrawal, rejection and retention also erase AI labels.
    trigger = (
        "CREATE TRIGGER erase_collection_ai_annotations "
        "AFTER UPDATE OF artifact_id ON collection_photos FOR EACH ROW "
        "WHEN (OLD.artifact_id IS NOT NULL AND NEW.artifact_id IS NULL) "
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "CREATE FUNCTION erase_collection_ai_annotations() RETURNS trigger "
            "LANGUAGE plpgsql AS $$ BEGIN "
            "DELETE FROM collection_ai_annotations WHERE photo_id = OLD.id; "
            "RETURN NEW; END; $$"
        )
        op.execute(trigger + "EXECUTE FUNCTION erase_collection_ai_annotations()")
    else:
        op.execute(
            trigger + "BEGIN DELETE FROM collection_ai_annotations WHERE photo_id = OLD.id; END"
        )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM collection_ai_annotations")):
        raise RuntimeError("AI annotations exist; keep the schema and roll back only the code")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER erase_collection_ai_annotations ON collection_photos")
        op.execute("DROP FUNCTION erase_collection_ai_annotations()")
    else:
        op.execute("DROP TRIGGER erase_collection_ai_annotations")
    op.drop_table("collection_ai_annotations")
