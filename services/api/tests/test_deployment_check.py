import shutil
from pathlib import Path

import pytest
from aevyra_api.deployment_check import readiness
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

CONFIG = Path(__file__).resolve().parents[1] / "alembic.ini"
LIVE = "0019_holdout_expiry"


@pytest.mark.integration
def test_forward_and_rollback_image_histories_against_postgres(tmp_path):
    from test_postgres_commercial import postgres_services

    config = Config(str(CONFIG))
    staged = ScriptDirectory.from_config(config)
    deployed_path = tmp_path / "deployed"
    shutil.copytree(
        staged.dir, deployed_path, ignore=shutil.ignore_patterns("0019*", "0020*", "__pycache__")
    )
    deployed = ScriptDirectory(str(deployed_path))
    assert deployed.get_current_head() == "0018_stripe_credit_purchases"
    assert staged.get_current_head() == "0020_photo_check_request_key"

    with postgres_services(revision=LIVE) as (sessions, *_):
        database = sessions.kw["bind"]
        with database.connect() as connection:
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            before = MigrationContext.configure(connection).get_current_heads()
            assert before == (LIVE,)
            assert not readiness(deployed, before)["ready"]
            assert not readiness(staged, before)["ready"]
            assert readiness(staged, before, upgrade_from=LIVE)["ready"]
            assert not readiness(deployed, before, upgrade_from=LIVE)["ready"]

        with database.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            command.check(config)

        with database.connect() as connection:
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            after = MigrationContext.configure(connection).get_current_heads()
            assert readiness(staged, after)["ready"]
            assert not readiness(deployed, after)["ready"]
            assert not readiness(staged, after, upgrade_from=LIVE)["ready"]
