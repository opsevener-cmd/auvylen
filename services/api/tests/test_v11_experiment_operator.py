"""Check the V1.1 operator review boundary with generated references."""

from types import SimpleNamespace
from unittest.mock import Mock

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
