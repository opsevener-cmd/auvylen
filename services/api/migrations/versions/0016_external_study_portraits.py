"""Preserve external study provenance independently of participant consent."""

import sqlalchemy as sa
from alembic import op

revision = "0016_external_study_portraits"
down_revision = "0015_study_ai_annotations"
branch_labels = None
depends_on = None

SOURCE_CHECK = (
    "(source_type = 'participant' AND member_id IS NOT NULL AND consent_id IS NOT NULL) "
    "OR (source_type = 'external_dataset' AND member_id IS NULL AND consent_id IS NULL)"
)


def _photos(*, upgrade: bool) -> None:
    db = op.get_bind()
    sqlite = db.dialect.name == "sqlite"
    if sqlite:
        # SQLite rebuilds this table for nullability changes. Its inbound references
        # are still valid when the replacement has been renamed to the original name.
        op.execute("PRAGMA defer_foreign_keys=ON")
    with op.batch_alter_table("collection_photos") as batch:
        if upgrade:
            batch.add_column(
                sa.Column(
                    "source_type", sa.String(20), nullable=False, server_default="participant"
                )
            )
            batch.create_check_constraint("ck_collection_photo_source", SOURCE_CHECK)
        else:
            batch.drop_constraint("ck_collection_photo_source", type_="check")
            batch.drop_column("source_type")
        for column in ("member_id", "consent_id"):
            batch.alter_column(column, existing_type=sa.Uuid(), nullable=upgrade)
    if sqlite:
        op.execute(
            "CREATE TRIGGER erase_collection_ai_annotations AFTER UPDATE OF artifact_id "
            "ON collection_photos FOR EACH ROW WHEN (OLD.artifact_id IS NOT NULL "
            "AND NEW.artifact_id IS NULL) BEGIN "
            "DELETE FROM collection_ai_annotations WHERE photo_id = OLD.id; END"
        )
        if db.exec_driver_sql("PRAGMA foreign_key_check").first() is not None:
            raise RuntimeError("Study photo migration produced invalid foreign keys")
        op.execute("PRAGMA defer_foreign_keys=OFF")


def upgrade() -> None:
    _photos(upgrade=True)
    op.create_table(
        "collection_external_portraits",
        sa.Column("photo_id", sa.Uuid(), sa.ForeignKey("collection_photos.id"), primary_key=True),
        sa.Column("import_batch_id", sa.Uuid(), nullable=False),
        sa.Column("filename", sa.String(200), nullable=False),
        sa.Column("dataset", sa.String(120), nullable=False),
        sa.Column("dataset_key", sa.String(120), nullable=False),
        sa.Column("subject_id", sa.String(80), nullable=False),
        sa.Column("subject_key", sa.String(80), nullable=False),
        sa.Column("age", sa.Integer(), nullable=False),
        sa.Column("sex", sa.String(40), nullable=False),
        sa.Column("source_url", sa.String(2083), nullable=False),
        sa.Column("licence", sa.String(500), nullable=False),
        sa.Column("attribution", sa.String(500), nullable=False),
        sa.Column("consent_scope_status", sa.String(30), nullable=False),
        sa.Column("file_sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("review_reference", sa.String(80), nullable=False),
        sa.Column("rights_sha256", sa.String(64), nullable=False),
        sa.Column("external_labels", sa.JSON(), nullable=False),
        sa.UniqueConstraint("dataset_key", "subject_key", name="uq_collection_external_subject"),
        sa.CheckConstraint("age >= 18", name="ck_collection_external_adult"),
        sa.CheckConstraint(
            "consent_scope_status = 'external_research_allowed'",
            name="ck_collection_external_scope",
        ),
    )
    trigger = (
        "CREATE TRIGGER erase_collection_external_portrait AFTER UPDATE OF artifact_id "
        "ON collection_photos FOR EACH ROW WHEN (OLD.artifact_id IS NOT NULL "
        "AND NEW.artifact_id IS NULL) "
    )
    delete = "DELETE FROM collection_external_portraits WHERE photo_id = OLD.id;"
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "CREATE FUNCTION erase_collection_external_portrait() RETURNS trigger "
            "LANGUAGE plpgsql AS $$ BEGIN " + delete + " RETURN NEW; END; $$"
        )
        op.execute(trigger + "EXECUTE FUNCTION erase_collection_external_portrait()")
    else:
        op.execute(trigger + "BEGIN " + delete + " END")


def downgrade() -> None:
    db = op.get_bind()
    if db.scalar(
        sa.text("SELECT count(*) FROM collection_photos WHERE source_type = 'external_dataset'")
    ):
        raise RuntimeError("External study portraits exist; keep the migration applied")
    if db.dialect.name == "postgresql":
        op.execute("DROP TRIGGER erase_collection_external_portrait ON collection_photos")
        op.execute("DROP FUNCTION erase_collection_external_portrait()")
    else:
        op.execute("DROP TRIGGER erase_collection_external_portrait")
    op.drop_table("collection_external_portraits")
    _photos(upgrade=False)
