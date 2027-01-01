"""Read the live Alembic revision and compare it to this image's packaged graph."""

import argparse
import json
import sys

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy.exc import SQLAlchemyError

from aevyra_api.config import Settings
from aevyra_api.database import build_engine


def readiness(
    script: ScriptDirectory, current: tuple[str, ...], *, upgrade_from: str | None = None
) -> dict[str, object]:
    heads = tuple(script.get_heads())
    revisions = {revision.revision for revision in script.walk_revisions()}
    # This project's rollout and rollback procedure is for one linear Alembic head.
    expected = (upgrade_from,) if upgrade_from else heads
    return {
        "expected_before_upgrade": upgrade_from,
        "database_revisions": list(current),
        "packaged_heads": list(heads),
        "ready": len(heads) == len(current) == 1
        and current == expected
        and current[0] in revisions,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="services/api/alembic.ini")
    parser.add_argument("--upgrade-from", help="Explicit expected database revision before upgrade")
    args = parser.parse_args()
    engine = None
    try:
        script = ScriptDirectory.from_config(Config(args.config))
        engine = build_engine(Settings())
        with engine.connect() as connection:
            if connection.dialect.name != "postgresql":
                raise ValueError("Deployment check requires PostgreSQL")
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            report = readiness(
                script,
                MigrationContext.configure(connection).get_current_heads(),
                upgrade_from=args.upgrade_from,
            )
        print(json.dumps(report, sort_keys=True))
        return 0 if report["ready"] else 1
    except (CommandError, OSError, RuntimeError, ValueError, SQLAlchemyError) as exc:
        # Config validation and driver error messages can contain connection inputs.
        print(f"Deployment readiness check failed ({type(exc).__name__})", file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
