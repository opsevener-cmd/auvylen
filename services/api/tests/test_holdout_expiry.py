from datetime import UTC, datetime, timedelta
from pathlib import Path
from runpy import run_path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError


def test_archive_retention(tmp_path):
    script = Path(__file__).resolve().parents[3] / "scripts/prune_backups.py"
    prune = run_path(str(script))["prune"]
    stamp = "auvylen-20260101T000000Z.tar.gz.gpg"
    expired = [tmp_path / (stamp + suffix) for suffix in ("", ".sha256", ".partial")]
    keep = [tmp_path / (stamp + ".manual"), tmp_path / stamp.replace("000000", "000001")]
    for item in expired + keep:
        item.touch()
    link = tmp_path / stamp.replace("2026", "2025")
    link.symlink_to(keep[0])
    cutoff = datetime(2026, 1, 17, tzinfo=UTC) - timedelta(hours=1)
    assert prune(tmp_path, cutoff, apply=False) == 3
    assert all(p.exists() for p in expired)
    assert prune(tmp_path, cutoff, apply=True) == 3
    assert prune(tmp_path, cutoff, apply=True) == 0
    assert link.is_symlink() and all(p.exists() for p in keep)


def seed(session, *, partition="holdout", status="CLOSED", marker="Policy\nHOLDOUT-3Y-V1", age=4):
    user = session.scalar(
        text("""
        INSERT INTO users (id, public_user_id, login_identifier, password_hash, role,
                           created_at, updated_at)
        VALUES (gen_random_uuid(), gen_random_uuid()::text, gen_random_uuid()::text,
                'fixture', 'user', now(), now()) RETURNING id
    """)
    )
    ids = {"u": user, "partition": partition, "status": status, "marker": marker, "age": age}
    ids["s"] = session.scalar(
        text("""
        INSERT INTO collection_studies
          (id,owner_id,title,partition,status,fixture_only,retention_days,revision,created_at)
        VALUES (gen_random_uuid(), :u, 'fixture', :partition, :status, false, 30, 1,
                now()-interval '5 years') RETURNING id
    """),
        ids,
    )
    ids["c"] = session.scalar(
        text("""
        INSERT INTO collection_consent_versions
          (id,study_id,version,sha256,text_en,text_zh,contact_en,contact_zh,rights_reference,
           created_at)
        VALUES (gen_random_uuid(),:s,1,'fixture',:marker,:marker,'en','zh','fixture',
                now()-interval '5 years') RETURNING id
    """),
        ids,
    )
    ids["p"] = session.scalar(
        text("""
        INSERT INTO collection_people (id,user_id,partition)
        VALUES (gen_random_uuid(),:u,:partition) RETURNING id
    """),
        ids,
    )
    ids["m"] = session.scalar(
        text("""
        INSERT INTO collection_members
          (id,study_id,person_id,role,consent_id,active,approved,created_at)
        VALUES (gen_random_uuid(),:s,:p,'rater',:c,true,true,now()-interval '5 years') RETURNING id
    """),
        ids,
    )
    session.execute(
        text("""
        INSERT INTO collection_receipts (id,member_id,consent_id,created_at)
        VALUES (gen_random_uuid(),:m,:c,now()-interval '5 years')
    """),
        ids,
    )
    session.execute(
        text("""
        INSERT INTO collection_audit (id,study_id,actor_ref,action,details,created_at)
        VALUES (gen_random_uuid(),:s,'fixture','study.governance','{"action":"close"}',
                now()-make_interval(years => :age))
    """),
        ids,
    )
    return ids["s"]


@pytest.mark.integration
def test_expiry_postgres():
    from test_postgres_commercial import postgres_services

    expire = text("DELETE FROM collection_studies s WHERE holdout_expired(s) RETURNING id")
    with postgres_services() as (sessions, *unused):
        with sessions.begin() as session:
            due = seed(session, age=3)
            recent = seed(session, age=2)
            seed(session, marker="NO-HOLDOUT-3Y-V1")
            seed(session, partition="development")
            seed(session, status="OPEN")
        with pytest.raises(DBAPIError, match="not eligible"), sessions.begin() as session:
            session.execute(
                text("""
                INSERT INTO collection_garbage (id,study_id,namespace,artifact_id,created_at)
                VALUES (gen_random_uuid(),:s,'study-holdout',gen_random_uuid(),now())
            """),
                {"s": due},
            )
            session.execute(expire)
        for sql in (
            "DELETE FROM collection_audit",
            "DELETE FROM collection_receipts",
            "DELETE FROM collection_consent_versions",
            "DELETE FROM collection_studies WHERE id=:s",
            "UPDATE collection_audit SET actor_ref='bad'",
            "TRUNCATE collection_audit",
        ):
            with pytest.raises(DBAPIError), sessions.begin() as session:
                session.execute(text(sql), {"s": recent})
        with sessions.begin() as session:
            assert list(session.scalars(expire)) == [due]
            assert not list(session.scalars(expire))
            for table in ("studies", "receipts", "members", "audit", "consent_versions"):
                assert session.scalar(text(f"SELECT count(*) FROM collection_{table}")) == 4
            assert session.scalar(text("SELECT count(*) FROM collection_people")) == 5
