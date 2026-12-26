"""Generated probe input and private release boundary tests."""

import hashlib
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from aevyra_api.photo_check.native import NATIVE_MODELS
from aevyra_api.studies import v11_probe
from aevyra_inference import v11_candidate


def test_probe_requires_live_pins_and_matching_paths(monkeypatch):
    settings = SimpleNamespace(
        research_mode=True,
        public_pilot=False,
        study_collection_enabled=True,
        private_model_root=Path("fixture"),
    )
    x = np.random.default_rng(45).normal(size=(60, 512))
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    labels = np.linspace(1, 5, 60)
    candidate = v11_candidate.fit(x, labels, labels, [f"{i:064x}" for i in range(60)])
    raw = v11_candidate.pack(replace(candidate, gain_125=True))
    pin = hashlib.sha256(raw).hexdigest()
    grant = SimpleNamespace(candidate_sha256=pin, valid_until=datetime(2099, 1, 1, tzinfo=UTC))
    sealed = SimpleNamespace(grant=grant, candidate=raw)
    store = Mock()
    store.open.return_value = sealed
    monkeypatch.setattr(v11_probe, "candidate_store", lambda _: store)
    model = Mock()
    model.embedding.side_effect = lambda payload: x[len(payload) % len(x)]
    model.head.predict.return_value = 3.0
    model.predict.return_value = 3.0
    monkeypatch.setattr(v11_probe, "PhotoRidge", lambda _: model)
    seal = "a" * 64
    with pytest.raises(ValueError, match="candidate pin"):
        v11_probe.probe(settings, None, seal, "b" * 64)
    model.embedding.assert_not_called()
    result = v11_probe.probe(settings, None, seal, pin)
    assert result["generated_inputs"] == 3
    assert result["consumer_enabled"] is False
    assert all(entry.version != candidate.version for entry in NATIVE_MODELS.values())
    assert all(entry.version != v11_candidate.GAIN_VERSION for entry in NATIVE_MODELS.values())
    model.predict.return_value = 4.0
    with pytest.raises(ValueError, match="predictions differ"):
        v11_probe.probe(settings, None, seal, pin)
    model.predict.return_value = 3.0
    store.open.side_effect = [sealed, sealed, sealed, ValueError("revoked")]
    with pytest.raises(ValueError, match="revoked"):
        v11_probe.probe(settings, None, seal, pin)
    settings.public_pilot = True
    with pytest.raises(ValueError, match="unavailable"):
        v11_probe.probe(settings, None, seal, pin)
