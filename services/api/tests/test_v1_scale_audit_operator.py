"""Synthetic operator-audit boundary checks; no study or weight access."""

from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from aevyra_api.studies import v1_scale_audit as audit
from aevyra_api.studies.legacy_photo_experiment import Material


def material():
    return Material(
        payloads=[b"synthetic-fixture"] * 90,
        labels=np.linspace(1, 5, 90),
        subjects=[f"fixture-{i}" for i in range(90)],
        digests=[],
        ratings=270,
    )


def test_explicit_v1_review_is_required_before_reading():
    settings = SimpleNamespace(
        research_mode=True, public_pilot=False, study_collection_enabled=True
    )
    review = SimpleNamespace(
        experiment_encoder="dinov2-vits14-onnx-v1", encoder_review_reference="fixture"
    )
    with pytest.raises(ValueError, match="explicit review"):
        audit.run(None, settings, "fixture", review)


def test_withdrawal_fences_results_and_clears_payloads(tmp_path, monkeypatch):
    data = material()
    model = Mock()
    model.predict.side_effect = list(data.labels)
    load = Mock(return_value=model)
    monkeypatch.setattr(audit, "PhotoRidge", load)
    live = Mock()
    result = audit.score_material(data, tmp_path, check_live=live)
    assert live.call_count == 12  # before load, nine batches, before/after metrics
    assert model.predict.call_count == 90
    assert not data.payloads
    assert result["hypothesis_raw_is_1_to_5"]["mae"] == 0
    assert result["release_eligible"] is False

    data = material()
    model.predict.side_effect = list(data.labels)
    live = Mock(side_effect=[None] * 11 + [ValueError("withdrawn")])
    with pytest.raises(ValueError, match="withdrawn"):
        audit.score_material(data, tmp_path, check_live=live)
    assert not data.payloads


def test_engine_policy_runs_before_data_access(monkeypatch):
    settings = SimpleNamespace(
        research_mode=True, public_pilot=False, study_collection_enabled=True
    )
    review = SimpleNamespace(
        experiment_encoder=audit.VERSION,
        encoder_review_reference="fixture",
        portraits=[SimpleNamespace(subject_key=str(i)) for i in range(60)],
    )
    policy = Mock(side_effect=RuntimeError("policy refused"))
    session = Mock()
    monkeypatch.setattr(audit.EngineRegistry, "check_policy", policy)
    monkeypatch.setattr(audit, "Session", session)
    with pytest.raises(RuntimeError, match="policy refused"):
        audit.run(None, settings, "fixture", review)
    policy.assert_called_once()
    assert policy.call_args.kwargs == {"production": False, "purpose": "research"}
    info = policy.call_args.args[0]
    assert info.version == audit.VERSION and info.research_allowed
    assert not info.production_enabled and not info.commercial_allowed
    session.assert_not_called()
