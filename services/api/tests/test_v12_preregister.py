"""Generated fixtures only. No real holdout or candidate is opened."""

import hashlib
import os
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID

import numpy as np
import pytest
from aevyra_api.studies import v12_preregister as pre
from aevyra_api.studies.models import StudyAudit
from test_credits import credits as credits
from test_studies import create, setup


def test_read_only_inspection(credits, tmp_path):
    data = setup(credits, tmp_path)
    title = "Authorized fixture study"
    with data.sessions() as session:
        assert pre.inspect_study(data, session, title).blockers == ("study_missing",)
    study, _ = create(credits)
    with data.sessions.begin() as session:
        report = pre.inspect_study(data, session, title)
        assert "wrong_partition" in report.blockers
        assert "fixture_only" in report.blockers
        assert study not in str(report.summary())
        session.add(
            StudyAudit(study_id=UUID(study), action="study.photo_submitted", actor_ref="fixture")
        )
    with data.sessions() as session:
        assert "prior_upload" in pre.inspect_study(data, session, title).blockers
    create(credits)
    with data.sessions() as session:
        assert pre.inspect_study(data, session, title).blockers == ("ambiguous_title",)


@pytest.mark.skipif(os.name != "posix", reason="Private Linux volume")
def test_private_plan_exclusive(tmp_path):
    tmp_path.chmod(0o755)
    with pytest.raises(ValueError):
        pre.save_private(tmp_path, b"fixture")
    tmp_path.chmod(0o700)
    pre.save_private(tmp_path, b"fixture")
    with pytest.raises(FileExistsError):
        pre.save_private(tmp_path, b"replacement")
    assert (tmp_path / "plan.json").read_bytes() == b"fixture"
    assert (tmp_path / "plan.json").stat().st_mode & 0o777 == 0o600


def test_preparation_uses_only_generated_pixels(monkeypatch):
    settings = SimpleNamespace(
        research_mode=True, public_pilot=False, study_collection_enabled=True
    )
    monkeypatch.setattr(pre, "Studies", MagicMock())
    ready = pre.Check(UUID(int=1), 1, UUID(int=2), UUID(int=3), ())
    blocked = pre.Check(None, None, None, None, ("study_missing",))
    inspect = MagicMock(side_effect=[ready, blocked, ready, ready, ready, blocked])
    monkeypatch.setattr(pre, "inspect_study", inspect)
    inputs = pre.Inputs(
        candidate_seal_sha256="a" * 64,
        candidate_sha256="b" * 64,
        review_sha256="c" * 64,
        development_review_reference="fixture-development",
        subject_overlap_review_reference="fixture-subjects",
    )
    plan = pre.human.V12Plan(
        study_id=ready.study_id,
        candidate_manifest_sha256=inputs.candidate_seal_sha256,
        candidate_sha256=inputs.candidate_sha256,
        development_collection_sha256=inputs.review_sha256,
        development_review_reference=inputs.development_review_reference,
        subject_overlap_review_reference=inputs.subject_overlap_review_reference,
        training_mean=3,
        training_median=3,
        development_photo_fingerprints=["d" * 64],
    )
    build = MagicMock(return_value=plan)
    monkeypatch.setattr(pre.human, "build_plan", build)
    runtime = MagicMock(valid_until=datetime.now(UTC))
    runtime.predict.return_value = np.array([3.5])
    monkeypatch.setattr(pre.human, "prepare", MagicMock(return_value=runtime))
    save = MagicMock()
    monkeypatch.setattr(pre, "save_private", save)
    assert pre.run(None, settings, "test", None)["status"] == "ready_to_prepare"
    assert pre.run(None, settings, "test", inputs)["status"] == "blocked"
    build.assert_not_called()
    result = pre.run(None, settings, "test", inputs)
    assert result["status"] == "prepared_for_custodian"
    assert result["candidate_manifest_sha256"] == "a" * 64
    assert result["plan_sha256"] == hashlib.sha256(save.call_args.args[1]).hexdigest()
    assert "fixture-development" not in str(result)
    assert "d" * 64 not in str(result)
    assert not result["registration_performed"]
    runtime.check_live.assert_called_once()
    with pytest.raises(ValueError, match="Study changed"):
        pre.run(None, settings, "test", inputs)
    save.assert_called_once()
