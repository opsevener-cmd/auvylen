import numpy as np
import pytest
from aevyra_inference import v12_candidate as v12
from aevyra_inference.v12_predictor import V12Predictor


def test_predictor_matches_normalized_candidate_and_rejects_invalid_embeddings():
    rng = np.random.default_rng(31)
    training = rng.normal(size=(60, 512))
    training /= np.linalg.norm(training, axis=1, keepdims=True)
    head = v12.fit(training, rng.uniform(1, 5, 60), [f"{i:064x}" for i in range(60)])
    predictor = V12Predictor(lambda payload: 3 * training[payload[0]], head)
    inputs = [b"\x01", b"\x02"]
    expected = head.predict(training[[1, 2]])
    np.testing.assert_allclose(predictor.predict_batch(inputs), expected, rtol=0, atol=1e-10)
    assert predictor.predict(inputs[0]) == pytest.approx(expected[0], abs=1e-10)
    for invalid in (np.zeros(512), np.full(512, np.nan), np.ones(511)):
        with pytest.raises(ValueError, match="embedding"):
            V12Predictor(lambda _, vector=invalid: vector, head).predict(inputs[0])
    with pytest.raises(ValueError, match="At least one"):
        predictor.predict_batch([])
