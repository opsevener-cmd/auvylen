"""Fixed probes run as the existing application UID inside a production container."""

import hashlib
import json
import sys

from aevyra_api.config import Settings
from aevyra_api.database import build_engine
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text


def revisions(connection):
    return {
        "database": list(MigrationContext.configure(connection).get_current_heads()),
        "image": ScriptDirectory.from_config(Config("/app/services/api/alembic.ini")).get_heads(),
    }


def retention(connection):
    study_id = connection.execute(
        text(
            "SELECT id FROM collection_studies WHERE title = 'Test1' "
            "AND partition = 'development' AND fixture_only"
        )
    ).scalar_one()
    args = {"study": study_id}
    expiry = connection.execute(
        text("""
            SELECT source_type, count(*) FILTER (WHERE review <> 'DELETED') AS remaining,
                   count(*) FILTER (WHERE review <> 'DELETED'
                                    AND expires_at <= now()) AS overdue,
                   count(*) FILTER (WHERE review = 'DELETED') AS deleted,
                   min(expires_at) FILTER (WHERE review <> 'DELETED') AS next_expiry,
                   max(expires_at) FILTER (WHERE review <> 'DELETED') AS last_expiry
            FROM collection_photos WHERE study_id = :study GROUP BY source_type
            ORDER BY source_type
        """),
        args,
    )
    audit = connection.execute(
        text("""
            SELECT action, count(*) AS events, max(created_at) AS latest
            FROM collection_audit WHERE study_id = :study AND action IN
            ('study.automatic_retention','study.derived_retention_authorized',
             'study.derived_retention_ended')
            GROUP BY action ORDER BY action
        """),
        args,
    )
    pin = connection.execute(
        text("""
            SELECT a.details ->> 'candidate_manifest_sha256'
            FROM collection_audit a JOIN collection_studies s ON a.study_id = s.id
            WHERE s.title = 'Test2-Holdout' AND s.partition = 'holdout'
            AND NOT s.fixture_only AND a.action = 'study.holdout_evaluation_plan'
        """)
    ).scalar_one_or_none()
    return {
        "test1_sources": [dict(row) for row in expiry.mappings()],
        "test1_audit": [dict(row) for row in audit.mappings()],
        "test1_pending_erasure": connection.execute(
            text("SELECT count(*) FROM collection_garbage WHERE study_id = :study"), args
        ).scalar_one(),
    }, pin


def v1(settings):
    from aevyra_api.photo_check.native import V1
    from aevyra_inference.photo_ridge import HEAD, HEAD_SHA256, VISION, VISION_SHA256

    root = V1.root(settings)
    results = {}
    for name, pin in ((HEAD, HEAD_SHA256), (VISION, VISION_SHA256)):
        try:
            with (root / name).open("rb") as source:
                results[name] = hashlib.file_digest(source, "sha256").hexdigest() == pin
        except OSError:
            results[name] = False
    return {
        "v1_hashes_match": results,
        "v1_standalone_switch_present": V1.switch(settings).is_file(),
    }


def check_candidate(engine, settings, pin):
    from aevyra_api.studies.v11_seal import RetainedGrant
    from aevyra_api.studies.v11_seal_operator import candidate_store, checker

    try:
        store = candidate_store(settings, human_only=True)
        if pin is None:
            return {"v12_authorization_verified": False, "error": "missing_registration"}
        item = store.open(pin, check_live=checker(engine, settings))
        if not isinstance(item.grant, RetainedGrant):
            return {"v12_authorization_verified": False, "error": "independent_grant_missing"}
        # Store.open checks both cleanup and renewal leases, the seal, and live eligibility.
        return {
            "v12_authorization_verified": True,
            "v12_private_evaluation_only": item.grant.private_evaluation_only,
            "v12_valid_until": item.grant.valid_until,
        }
    except (OSError, RuntimeError, ValueError) as exc:
        return {"v12_authorization_verified": False, "error": type(exc).__name__}


def main(operation):
    settings = Settings()
    if operation == "models":
        return v1(settings)
    engine = build_engine(settings)
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '5s'")
            connection.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
            if operation == "revision":
                return revisions(connection)
            report, pin = retention(connection)
        report.update(check_candidate(engine, settings, pin))
        # Presence is diagnostic only. The source-bound seal must disappear after expiry.
        report["v11_seal_present"] = (
            settings.private_model_root.parent / "v11-private-candidate" / "candidate.seal"
        ).is_file()
        return report
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        if len(sys.argv) != 2 or sys.argv[1] not in {"models", "revision", "retention"}:
            raise ValueError("Unsupported probe")
        print(json.dumps(main(sys.argv[1]), default=lambda value: value.isoformat()))
    except Exception as exc:
        # Validation and driver exceptions can contain settings or private inputs.
        print(json.dumps({"probe_error": type(exc).__name__}))
        raise SystemExit(1) from None
