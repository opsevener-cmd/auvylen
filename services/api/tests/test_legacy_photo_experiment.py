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
