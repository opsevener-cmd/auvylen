"""Check the V1.1 operator review boundary with generated references."""

from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import numpy as np
import pytest
from aevyra_api.studies import v11_experiment as experiment
from aevyra_inference.extractors import DINOV2
from aevyra_inference.photo_ridge import VERSION


def test_both_encoders_need_matching_roster_reviews():
    clip = dict(
        experiment_encoder=VERSION,
        encoder_review_reference="synthetic-clip",
        source_id="fixture",
        source_revision=2,
        portraits=("p1",),
        raters=("r1",),
    )
    alternate = {**clip, "experiment_encoder": DINOV2, "encoder_review_reference": "synthetic-alt"}
    experiment.validate_reviews(SimpleNamespace(**clip), SimpleNamespace(**alternate))
    for change in (
        {"portraits": ("p2",)},
        {"source_revision": 3},
        {"encoder_review_reference": None},
    ):
        with pytest.raises(ValueError, match="separate review"):
            experiment.validate_reviews(
                SimpleNamespace(**clip), SimpleNamespace(**(alternate | change))
            )


def test_wrong_review_refused_before_any_dataset_access(monkeypatch):
    database = Mock()
    live_check = Mock()
    monkeypatch.setattr(experiment, "live_check", live_check)
    settings = SimpleNamespace(
        research_mode=True, public_pilot=False, study_collection_enabled=True
    )
    review = SimpleNamespace(experiment_encoder=DINOV2, encoder_review_reference="synthetic")
    with pytest.raises(ValueError, match="exact V1"):
        experiment.run(database, settings, review, None)
    assert database.mock_calls == []
    live_check.assert_not_called()


def test_candidate_preview_rejects_alternate_before_data_access(monkeypatch):
    database = Mock()
    live_check = Mock()
    monkeypatch.setattr(experiment, "live_check", live_check)
    settings = SimpleNamespace(
        research_mode=True, public_pilot=False, study_collection_enabled=True
    )
    clip = dict(
        experiment_encoder=VERSION,
        encoder_review_reference="synthetic-clip",
        source_id="fixture",
        source_revision=2,
        portraits=("p1",),
        raters=("r1",),
    )
    alternate = {**clip, "experiment_encoder": DINOV2, "encoder_review_reference": "synthetic-alt"}
    with pytest.raises(ValueError, match="only the reviewed CLIP encoder"):
        experiment.run(
            database,
            settings,
            SimpleNamespace(**clip),
            SimpleNamespace(**alternate),
            candidate_preview=True,
        )
    assert database.mock_calls == []
    live_check.assert_not_called()


def test_human_only_never_opens_old_head_or_seals(monkeypatch, tmp_path):
    settings = SimpleNamespace(
        research_mode=True,
        public_pilot=False,
        study_collection_enabled=True,
        study_export_min_raters=3,
        private_model_root=tmp_path,
        private_upload_root=tmp_path,
    )
    review = SimpleNamespace(
        experiment_encoder=VERSION,
        encoder_review_reference="fixture",
        source_revision=1,
        portraits=[SimpleNamespace(subject_key=str(i)) for i in range(60)],
    )
    material = SimpleNamespace(
        payloads=[b"generated"] * 60,
        ratings=180,
        labels=np.linspace(1, 5, 60),
        subjects=[str(i) for i in range(60)],
        digests=[f"{i:064x}" for i in range(60)],
    )
    monkeypatch.setattr(experiment, "Session", MagicMock())
    monkeypatch.setattr(experiment, "find_study", Mock())
    monkeypatch.setattr(experiment, "live_check", Mock())
    monkeypatch.setattr(experiment, "read_material", Mock(return_value=material))
    legacy = Mock(side_effect=AssertionError("legacy model accessed"))
    monkeypatch.setattr(experiment, "PhotoRidge", legacy)
    vision = Mock()
    vision.embedding.side_effect = [np.array([1.0, v]) for v in material.labels]
    monkeypatch.setattr(experiment, "ClipVision", Mock(return_value=vision))
    with pytest.raises(ValueError, match="Human-only"):
        experiment.run(Mock(), settings, review, None, human_only=True, candidate_preview=True)
    report = experiment.run(Mock(), settings, review, None, human_only=True)
    legacy.assert_not_called()
    assert vision.embedding.call_count == 60
    assert "v1_head_sha256" not in report
    assert report["legacy_head_used"] is False and report["checkpoint_written"] is False
    assert report["consumer_enabled"] is False and report["ai_labels_used"] is False
    assert material.payloads == []
