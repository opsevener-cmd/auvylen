"""Generated numerical fixtures exercise V1.1 fitting, without private inputs."""

import hashlib

import numpy as np
import pytest
from aevyra_inference.v11_experiment import evaluate, forecast


def test_ridge_path_preserves_unpenalized_intercept():
    train = np.asarray([[0.0], [1.0], [2.0]])
    held = np.asarray([[1.0], [3.0]])
    target = np.asarray([2.0, 4.0, 6.0])
    linear = forecast(train, target, held, 0, (1e-7, 1e7))
    np.testing.assert_allclose(linear[:, 0], [4, 8], atol=1e-6)
    np.testing.assert_allclose(linear[:, 1], [4, 4], atol=1e-5)
    rbf = forecast(train, target, np.asarray([[1.0]]), 1, (0.1,))
    assert rbf[0, 0] == pytest.approx(4)


def test_nested_comparison_uses_original_scale_and_is_order_stable():
    rng = np.random.default_rng(381)
    signal = np.linspace(1, 5, 30).repeat(2)
    features = {"linear_signal": signal[:, None], "noise": rng.normal(size=(60, 2))}
    baseline = 7 - signal
    groups = [f"synthetic-{i // 2}" for i in range(60)]
    hashes = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(60)]
    run = evaluate(features, signal, baseline, groups, hashes, check_live=lambda: None)
    scores = run["outer_cv"]
    assert run["photos"] == 60 and run["subjects"] == 30
    assert scores["v1"]["spearman"] == pytest.approx(-1)
    assert scores["v1"]["pearson"] == pytest.approx(-1)
    assert scores["v11"]["spearman"] > 0.98
    assert scores["v11"]["pearson"] > 0.98
    assert scores["v11"]["mae"] < 0.1
    assert scores["v11"]["rmse"] < scores["v1"]["rmse"]
    for name in ("mean_baseline", "median_baseline"):
        assert set(scores[name]) == {"mae", "rmse"}
        assert scores["v11"]["mae"] < scores[name]["mae"]
        assert scores["v11"]["rmse"] < scores[name]["rmse"]
    assert scores["v11"]["prediction_std"] > scores["v1"]["prediction_std"]
    assert abs(scores["v11"]["bias"]) < 0.1
    assert run["suggested_full_development_recipe"].startswith("linear_signal/")
    assert run["independent_holdout_evaluated"] is False and run["checkpoint_written"] is False
    order = np.arange(60)[::-1]
    reordered = evaluate(
        {key: val[order] for key, val in features.items()},
        signal[order],
        baseline[order],
        list(reversed(groups)),
        list(reversed(hashes)),
        check_live=lambda: None,
    )
    assert run == reordered
    with pytest.raises(ValueError, match="1–5"):
        evaluate(features, signal + 2, baseline, groups, hashes, check_live=lambda: None)
    with pytest.raises(ValueError, match="distinct photos"):
        evaluate(features, signal, baseline, groups, [hashes[0]] * 60, check_live=lambda: None)


def test_live_check_can_end_experiment_before_any_report():
    labels = np.linspace(1, 5, 60)
    hashes = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(60)]

    def withdrew():
        raise ValueError("review expired")

    with pytest.raises(ValueError, match="review expired"):
        evaluate(
            {"clip": labels[:, None]},
            labels,
            labels,
            [str(i) for i in range(60)],
            hashes,
            check_live=withdrew,
        )
