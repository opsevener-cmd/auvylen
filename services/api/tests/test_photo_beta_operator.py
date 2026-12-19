"""Private model installation and release controls. No production artifacts in CI."""

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path

import pytest
from aevyra_api.config import Settings
from pydantic import SecretStr

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/photo_beta.py"
spec = importlib.util.spec_from_file_location("photo_beta", SCRIPT)
operator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(operator)


def test_status_and_blocked_activation_never_expose_private_data(tmp_path):
    root = tmp_path / "photo-check-beta"
    root.mkdir()
    (root / "release.json").write_text('{"review_reference":"private-value"}')
    (root / operator.HEAD).write_bytes(b"truncated")
    for action in ("status", "enable"):
        result = subprocess.run(
            [sys.executable, "-c", SCRIPT.read_text(), action],
            env={**os.environ, "APP_ENV": "test", "PRIVATE_MODEL_ROOT": str(tmp_path)},
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == (0 if action == "status" else 1)
        assert "private-value" not in result.stdout + result.stderr
        report = json.loads(result.stdout)
        assert report["review"] == "invalid_schema"
        assert report["encoder"] == "missing"
        assert report["ridge"] == "hash_mismatch"
        assert report["flag"] is False
        assert not (root / "enabled").exists()


def test_stage_validates_before_linking_and_cannot_overwrite(tmp_path, monkeypatch):
    root = tmp_path / "photo-check-beta"
    pin = hashlib.sha256(b"fixture").hexdigest()
    monkeypatch.setitem(operator.FILES, "ridge", ("fixture.npz", pin, 7))
    for bad in (b"bad", b"too long"):
        with pytest.raises(ValueError):
            operator.stage(root, "ridge", BytesIO(bad))
        assert list(root.iterdir()) == []
    with pytest.raises(ValueError):
        operator.stage(root, "review", BytesIO(b"{}"))
    operator.stage(root, "ridge", BytesIO(b"fixture"))
    path = root / "fixture.npz"
    assert path.read_bytes() == b"fixture" and path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        operator.stage(root, "ridge", BytesIO(b"fixture"))
    (root / "enabled").touch()
    with pytest.raises(ValueError):
        operator.stage(root, "encoder", BytesIO(b"fixture"))


def test_failed_probe_cannot_enable_and_disable_needs_no_weights(tmp_path, monkeypatch):
    root = tmp_path / "photo-check-beta"
    root.mkdir()
    settings = Settings(
        api_environment="test",
        private_model_root=tmp_path,
        free_hook_enabled=True,
        free_hook_paid_tier_confirmed=True,
        gemini_api_key=SecretStr("AQ.Ab8RN6-test-only-dummy-key-not-real.0123456789abcd"),
        _env_file=None,
    )
    monkeypatch.setattr(
        operator,
        "inspect_file",
        lambda root, kind: "policy_passed" if kind == "review" else "verified",
    )
    monkeypatch.setattr(operator, "check_release", lambda *args, **kwargs: None)

    def fail(root):
        raise RuntimeError("private-details")

    monkeypatch.setattr(operator, "self_test", fail)
    report, code = operator.run("enable", settings, BytesIO())
    assert code == 1 and report["self_test"] == "failed"
    assert "private-details" not in str(report)
    assert not (root / "enabled").exists()
    monkeypatch.setattr(operator, "self_test", lambda root: None)
    assert operator.run("check", settings, BytesIO())[1] == 0
    assert not (root / "enabled").exists()
    settings.free_hook_enabled = False
    assert operator.run("enable", settings, BytesIO())[1] == 1
    assert not (root / "enabled").exists()
    settings.free_hook_enabled = True
    assert operator.run("enable", settings, BytesIO())[1] == 0
    assert (root / "enabled").is_file()
    monkeypatch.setattr(operator, "self_test", fail)
    for _ in range(2):
        assert operator.run("disable", settings, BytesIO()) == ({"flag": False}, 0)
        assert not (root / "enabled").exists()


@pytest.mark.skipif(not os.getenv("PHOTO_BETA_TEST_ROOT"), reason="Private model files required")
def test_real_weights_pass_probe():
    operator.self_test(Path(os.environ["PHOTO_BETA_TEST_ROOT"]))
