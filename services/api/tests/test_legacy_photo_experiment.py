"""Synthetic mathematical fixtures; no participant data or installed model weights."""

import hashlib
from unittest.mock import Mock

import numpy as np
import pytest
from aevyra_api.studies import legacy_photo_experiment as experiment
from aevyra_inference.extractors import BASELINE


def material():
    count = 90
    return experiment.Material(
        payloads=[b"fixture"] * count,
        labels=np.linspace(1, 5, count),
        subjects=[f"fixture-{i}" for i in range(count)],
        digests=[hashlib.sha256(str(i).encode()).hexdigest() for i in range(count)],
        ratings=count * 3,
    )


def test_live_checks_fence_fit_and_metric_publication(tmp_path, monkeypatch):
    matrix = np.random.default_rng(1).normal(size=(90, 3))
    monkeypatch.setattr(experiment, "create_extractor", lambda *_: object())
    monkeypatch.setattr(experiment, "features", lambda *_: matrix)
    check_live = Mock()
    data = material()
    report = experiment.fit_material(data, BASELINE, tmp_path, check_live=check_live)
    assert check_live.call_count == 3
    assert not data.payloads
    assert report["train_photos"] == 72
    assert report["validation_photos"] == 18
    assert report["checkpoint_written"] is False
    assert report["release_eligible"] is False

    # A withdrawal after extraction aborts before the training objective is evaluated.
    evaluate = Mock(wraps=experiment.evaluate)
    monkeypatch.setattr(experiment, "evaluate", evaluate)
    check_live = Mock(side_effect=[None, ValueError("source withdrawn")])
    with pytest.raises(ValueError, match="source withdrawn"):
        experiment.fit_material(material(), BASELINE, tmp_path, check_live=check_live)
    evaluate.assert_not_called()

    # A later withdrawal also suppresses the aggregate report.
    check_live = Mock(side_effect=[None, None, ValueError("source withdrawn")])
    with pytest.raises(ValueError, match="source withdrawn"):
        experiment.fit_material(material(), BASELINE, tmp_path, check_live=check_live)
    evaluate.assert_called_once()


def test_grouped_protocol_uses_reviewed_material_and_live_fences(tmp_path, monkeypatch):
    matrix = np.random.default_rng(3).normal(size=(90, 3))
    chip = Mock(return_value={"experiment": experiment.PROTOCOL, "release_eligible": False})
    monkeypatch.setattr(experiment, "create_extractor", lambda *_: object())
    monkeypatch.setattr(experiment, "features", lambda *_: matrix)
    monkeypatch.setattr(experiment, "evaluate_grouped", chip)
    ordinary = Mock()
    monkeypatch.setattr(experiment, "evaluate", ordinary)

    live = Mock()
    data = material()
    report = experiment.fit_material(
        data, BASELINE, tmp_path, check_live=live, protocol=experiment.PROTOCOL
    )
    assert report["experiment"] == experiment.PROTOCOL
    assert not data.payloads
    assert live.call_count == 3
    assert chip.call_args.kwargs["check_live"] is live
    assert chip.call_args.args[0] is matrix
    assert chip.call_args.args[2] == data.digests
    assert chip.call_args.args[3] == data.subjects
    ordinary.assert_not_called()

    live = Mock(side_effect=[None, ValueError("source withdrawn")])
    with pytest.raises(ValueError, match="source withdrawn"):
        experiment.fit_material(
            material(), BASELINE, tmp_path, check_live=live, protocol=experiment.PROTOCOL
        )
    assert chip.call_count == 1


def test_unknown_protocol_refused_before_access(tmp_path):
    live = Mock()
    with pytest.raises(ValueError, match="Unknown private experiment protocol"):
        experiment.fit_material(material(), BASELINE, tmp_path, check_live=live, protocol="typo")
    live.assert_not_called()
