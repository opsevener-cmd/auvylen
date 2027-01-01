"""Regression checks for the fixed-operation release gate."""

import json
import runpy
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

DISPATCHER = Path(__file__).resolve().parents[3] / "deploy" / "vps-ops" / "auvylen-ops"


@pytest.mark.parametrize("operation", ["deploy", "rollback"])
@pytest.mark.parametrize("lost_override", [False, True])
def test_release_requires_exact_environment_and_single_use_approval(
    operation, lost_override, tmp_path, monkeypatch
):
    dispatcher = runpy.run_path(str(DISPATCHER))
    release = dispatcher["release"]
    scope = release.__globals__
    revision = "0020_photo_check_request_key"
    before, after, worker = ("sha256:" + c * 64 for c in "abc")
    ref = "auvylen-api:reviewed"
    volume = "auvylen-b_auvylen_private"
    ticket = tmp_path / f"{operation}.json"
    ticket.write_text(
        json.dumps(
            {
                "expires_at": (datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
                "from_api": before,
                "worker": worker,
                "to_id": after,
                "to_ref": ref,
                "revision": revision,
            }
        )
    )
    (tmp_path / "release.lock").touch()
    actions = []

    def fake_docker(*args, **kwargs):
        if args[0] == "image":
            if args[-1] == after:
                return '["PATH=/app/.venv/bin:/usr/bin"]'
            return after
        if "config" in args:
            return json.dumps(
                {
                    "services": {
                        "api": {
                            "image": ref,
                            "volumes": [
                                {
                                    "type": "volume",
                                    "source": "private",
                                    "target": "/var/lib/auvylen",
                                }
                            ],
                            "environment": {"APP_ENV": "production"},
                        }
                    },
                    "volumes": {"private": {"name": volume}},
                }
            )
        assert not ticket.exists()
        assert "--no-deps" in args
        assert "worker" not in args
        if "run" in args:
            assert args[-2:] == ("-m", "aevyra_api.deployment_check")
            actions.append("preflight")
        else:
            assert args[-1] == "api"
            assert "--no-build" in args and "--wait" in args
            actions.append("replace")

    def fake_inspect(container, field):
        if field == ".Config.Env":
            env = ["PATH=/app/.venv/bin:/usr/bin", "APP_ENV=production"]
            if lost_override:
                env.append("STUDY_HOLDOUT_REAL_EVALUATION_ENABLED=false")
            return env
        if container == "worker":
            return worker
        return after if "replace" in actions else before

    def fake_probe(service, check):
        if check == "retention":
            assert service == "worker"
            return {"v12_authorization_verified": True}
        if check == "models":
            return {"v1_hashes_match": {"encoder": True, "head": True}}
        return {"database": [revision], "image": [revision]}

    monkeypatch.setitem(scope, "ROOT", tmp_path)
    monkeypatch.setitem(scope, "trusted_file", lambda name: tmp_path / name)
    monkeypatch.setitem(scope, "container", lambda service, **kwargs: service)
    monkeypatch.setitem(scope, "inspect", fake_inspect)
    monkeypatch.setitem(scope, "private_mount", lambda _: volume)
    monkeypatch.setitem(scope, "docker", fake_docker)
    monkeypatch.setitem(scope, "probe", fake_probe)

    if lost_override:
        with pytest.raises(dispatcher["Refused"], match="Target API environment differs"):
            release(operation)
        assert ticket.exists()
        assert not actions
        return

    assert release(operation)["api_image"] == after
    assert actions == ["preflight", "replace"]
    with pytest.raises(dispatcher["Refused"], match="No administrator approval ticket"):
        release(operation)
    assert actions == ["preflight", "replace"]


@pytest.mark.parametrize("args", [["retention", "extra"], ["docker"], ["deploy", "--force"], []])
def test_dispatcher_refuses_unlisted_argument_vectors(args, monkeypatch):
    dispatcher = runpy.run_path(str(DISPATCHER))
    monkeypatch.setattr("os.geteuid", lambda: 0)
    monkeypatch.setattr("os.umask", lambda value: 0)
    monkeypatch.setattr("sys.argv", [str(DISPATCHER), *args])
    assert dispatcher["main"]() == 2
