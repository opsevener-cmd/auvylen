"""Generated numerical fixtures exercise V1.1 fitting, without private inputs."""

import hashlib

import numpy as np
import pytest
from aevyra_inference.v11_experiment import calibrate_v1, evaluate, forecast, score_tails


def test_ridge_path_preserves_unpenalized_intercept():
    train = np.asarray([[0.0], [1.0], [2.0]])
    held = np.asarray([[1.0], [3.0]])
    target = np.asarray([2.0, 4.0, 6.0])
    linear = forecast(train, target, held, 0, (1e-7, 1e7))
    np.testing.assert_allclose(linear[:, 0], [4, 8], atol=1e-6)
    np.testing.assert_allclose(linear[:, 1], [4, 4], atol=1e-5)
    rbf = forecast(train, target, np.asarray([[1.0]]), 1, (0.1,))
    assert rbf[0, 0] == pytest.approx(4)


def test_monotone_calibration_uses_training_only():
    raw = np.asarray([1.0, 2.0, 3.0])
    human = np.asarray([2.0, 4.0, 6.0])
    held = np.asarray([1.5, 4.0])
    result = calibrate_v1(raw, human, held)
    np.testing.assert_allclose(result["v1_offset"], [3.5, 6.0])
    np.testing.assert_allclose(result["v1_affine"], [3.0, 8.0])
    np.testing.assert_allclose(result["v1_spread"], [3.0, 8.0])
    reversed_result = calibrate_v1(raw, human[::-1], held)
    np.testing.assert_allclose(reversed_result["v1_affine"], [4.0, 4.0])
    constant = calibrate_v1(np.ones(3), human, held)
    np.testing.assert_allclose(constant["v1_affine"], [4.0, 4.0])
    np.testing.assert_allclose(constant["v1_spread"], [4.0, 4.0])


def test_nested_comparison_uses_original_scale_and_is_order_stable():
    rng = np.random.default_rng(381)
    signal = np.linspace(1, 5, 30).repeat(2)
    features = {"linear_signal": signal[:, None], "noise": rng.normal(size=(60, 2))}
    baseline = 7 - signal
    groups = [f"synthetic-{i // 2}" for i in range(60)]
    hashes = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(60)]
    run = evaluate(features, signal, baseline, groups, hashes, check_live=lambda: None)
    scores = run["outer_cv"]
    tails = run["human_quartile_tails"]
    assert tails["middle"]["photos"] == 28
    assert run["fixed_blend_gains"] == {}
    for band in (tails["low"], tails["high"]):
        assert band["photos"] == 16 and band["subjects"] == 8
        assert set(band["models"]) == {
            "v1",
            "v11",
            "v11_blend",
            "v1_offset",
            "v1_affine",
            "v1_spread",
        }
    assert tails["high"]["models"]["v1"]["bias"] < 0
    assert tails["low"]["models"]["v1"]["bias"] > 0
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
    assert run["blend_weight_calibrated_v1"] == 0.5
    for name in ("v1_offset", "v1_affine", "v1_spread", "v11_blend"):
        assert np.isfinite(scores[name]["mae"])
        assert np.isfinite(scores[name]["rmse"])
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


def test_calibration_is_compared_on_identical_held_subjects():
    labels = np.linspace(1, 5, 60)
    raw = 0.5 * (1 + 1.5 * (labels - 1)) + 0.75
    hashes = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(60)]
    result = evaluate(
        {"clip": labels[:, None]},
        labels,
        raw,
        [str(i) for i in range(60)],
        hashes,
        check_live=lambda: None,
    )
    scores = result["outer_cv"]
    assert scores["v1_affine"]["mae"] < 1e-10
    assert scores["v1_spread"]["mae"] < 1e-10
    assert scores["v1_affine"]["spearman"] == pytest.approx(1)
    assert scores["v1_affine"]["mae"] < scores["v1"]["mae"]
    assert scores["v1_offset"]["mae"] > scores["v1_affine"]["mae"]
    assert scores["v11_blend"]["mae"] == pytest.approx(0.5 * scores["v11"]["mae"])


def test_score_tails_clip_each_repeat_and_suppress_small_or_overlapping_bands():
    target = np.repeat([2.0, 4.0, 6.0], 5)
    groups = [str(i) for i in range(len(target))]
    predictions = {"model": [target - 2, target + 2]}
    tails = score_tails(target, groups, predictions)
    assert tails is not None
    assert tails["low"]["models"]["model"] == {"prediction_mean": 2.5, "bias": 0.5, "mae": 1.5}
    assert tails["high"]["models"]["model"] == {"prediction_mean": 5.5, "bias": -0.5, "mae": 1.5}
    assert score_tails(np.ones_like(target), groups, predictions) is None
    groups[-1] = groups[-2]
    assert score_tails(target, groups, predictions) is None


def test_fixed_blend_gains_are_centered_on_each_training_fold():
    labels = np.linspace(1, 5, 60)
    target = 1 + 1.5 * (labels - 1)
    hashes = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(60)]
    # Constant features predict the training mean. The affine control is exact,
    # so the unscaled fixed blend halves the training-mean baseline error.
    result = evaluate(
        {"clip-b32-q8-ridge-all197-v1": np.ones((60, 2)), "other": labels[:, None]},
        labels,
        target,
        [str(i) for i in range(60)],
        hashes,
        check_live=lambda: None,
    )
    gains = {"fixed_blend": 1.0, "fixed_blend_125": 1.25, "fixed_blend_150": 1.5}
    assert result["fixed_blend_gains"] == gains
    for name, gain in gains.items():
        for row in [*result["outer_repeat_metrics"], result["outer_cv"]]:
            assert row[name]["mae"] == pytest.approx((1 - gain / 2) * row["mean_baseline"]["mae"])
        for band in result["human_quartile_tails"].values():
            assert name in band["models"]
    assert result["outer_cv"]["v11_blend"]["mae"] < result["outer_cv"]["fixed_blend"]["mae"]
    assert result["checkpoint_written"] is False
