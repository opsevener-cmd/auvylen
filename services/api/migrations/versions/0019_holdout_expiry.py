"""Opt-in PostgreSQL holdout expiry. SQLite fixtures retain unconditional guards."""

from alembic import op

revision = "0019_holdout_expiry"
down_revision = "0018_stripe_credit_purchases"
branch_labels = None
depends_on = None

TABLES = ("collection_consent_versions", "collection_receipts", "collection_audit")


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    # Only immutable version one opts in. Use the final close, never seal invalidation,
    # a withdrawal, a late purge or a mutable study title as the clock.
    op.execute("""
        CREATE FUNCTION holdout_expired(s collection_studies) RETURNS boolean
        LANGUAGE sql STABLE SET timezone = 'UTC' SET search_path FROM CURRENT AS $$
          SELECT s.partition = 'holdout' AND NOT s.fixture_only
            AND s.status IN ('CLOSED','SEALED')
            AND EXISTS (SELECT 1 FROM collection_consent_versions v
              WHERE v.study_id = s.id AND v.version = 1
              AND rtrim(v.text_en,chr(13)||chr(10)||' ')
                  ~ ('(^|'||chr(10)||')HOLDOUT-3Y-V1$')
              AND rtrim(v.text_zh,chr(13)||chr(10)||' ')
                  ~ ('(^|'||chr(10)||')HOLDOUT-3Y-V1$'))
            AND EXISTS (SELECT 1 FROM collection_audit a
              WHERE a.study_id = s.id AND a.action = 'study.governance'
              AND a.details->>'action' = 'close'
              AND a.created_at >= s.created_at
              AND a.created_at + interval '3 years' <= CURRENT_TIMESTAMP)
            AND NOT EXISTS (SELECT 1 FROM collection_audit a
              WHERE a.study_id = s.id AND a.action = 'study.governance'
              AND a.details->>'action' IN ('open','close')
              AND a.created_at + interval '3 years' > CURRENT_TIMESTAMP)
        $$
    """)
    # Direct evidence deletion always fails. Even a nested delete needs the actual
    # parent gone. The immediate FK prevents any orphan surviving a failed cleanup.
    for table in TABLES:
        op.execute(f"DROP TRIGGER immutable_{table} ON {table}")
        op.execute(
            f"CREATE TRIGGER immutable_{table} BEFORE UPDATE OR TRUNCATE ON {table} "
            f"FOR EACH STATEMENT EXECUTE FUNCTION reject_{table}_mutation()"
        )
        parent = (
            "(SELECT study_id FROM collection_members WHERE id = OLD.member_id)"
            if table == "collection_receipts"
            else "OLD.study_id"
        )
        op.execute(f"""
            CREATE FUNCTION protect_{table}() RETURNS trigger
            LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
            DECLARE parent_id uuid;
            BEGIN
              parent_id := {parent};
              IF pg_trigger_depth() <> 2 OR parent_id IS NULL OR
                EXISTS (SELECT 1 FROM collection_studies WHERE id = parent_id) THEN
                RAISE EXCEPTION 'Immutable consent evidence';
              END IF;
              RETURN OLD;
            END; $$
        """)
        op.execute(
            f"CREATE TRIGGER protect_{table} BEFORE DELETE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION protect_{table}()"
        )
    op.execute("""
        CREATE FUNCTION expire_holdout() RETURNS trigger
        LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
        BEGIN
          IF holdout_expired(OLD) IS NOT TRUE OR
             EXISTS (SELECT 1 FROM collection_photos WHERE study_id = OLD.id
                     AND (artifact_id IS NOT NULL OR review <> 'DELETED')) OR
             EXISTS (SELECT 1 FROM collection_garbage WHERE study_id = OLD.id) OR
             EXISTS (SELECT 1 FROM collection_exports WHERE study_id = OLD.id) THEN
            RAISE EXCEPTION 'Study not eligible for record expiry';
          END IF;
          DELETE FROM collection_assignments WHERE study_id = OLD.id;
          DELETE FROM collection_photos WHERE study_id = OLD.id;
          DELETE FROM collection_receipts WHERE member_id IN
            (SELECT id FROM collection_members WHERE study_id = OLD.id);
          DELETE FROM collection_members WHERE study_id = OLD.id;
          DELETE FROM collection_consent_versions WHERE study_id = OLD.id;
          DELETE FROM collection_audit WHERE study_id = OLD.id;
          RETURN OLD;
        END; $$
    """)
    # AFTER means the parent is gone. Sort before PostgreSQL's RI_ConstraintTrigger
    # checks so all child removals and the parent deletion commit together.
    op.execute("""
        CREATE TRIGGER "A_expire_holdout" AFTER DELETE ON collection_studies
        FOR EACH ROW EXECUTE FUNCTION expire_holdout()
    """)


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute('DROP TRIGGER "A_expire_holdout" ON collection_studies')
    op.execute("DROP FUNCTION expire_holdout()")
    op.execute("DROP FUNCTION holdout_expired(collection_studies)")
    for table in TABLES:
        op.execute(f"DROP TRIGGER protect_{table} ON {table}")
        op.execute(f"DROP FUNCTION protect_{table}()")
        op.execute(f"DROP TRIGGER immutable_{table} ON {table}")
        op.execute(
            f"CREATE TRIGGER immutable_{table} BEFORE UPDATE OR DELETE OR TRUNCATE ON {table} "
            f"FOR EACH STATEMENT EXECUTE FUNCTION reject_{table}_mutation()"
        )
