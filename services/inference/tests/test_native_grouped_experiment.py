"""Synthetic-only tests for nested, subject-grouped development evaluation."""

import hashlib
import unittest
from unittest.mock import Mock, patch

import numpy as np
from aevyra_inference import native_grouped_experiment as experiment
from aevyra_inference.native_selection import grouped_folds


def fixture(n=90):
    rng = np.random.default_rng(813)
    x = rng.normal(size=(n, 6))
    y = np.clip(3 + 0.65 * x[:, 0] - 0.4 * x[:, 1], 1, 5)
    digests = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(n)]
    subjects = [f"synthetic-{i // 2}" for i in range(n)]
    return x, y, digests, subjects


class TestGroupedExperiment(unittest.TestCase):
    def test_paired_out_of_fold_metrics_and_no_release(self):
        x, y, digests, subjects = fixture()
        live = Mock()
        result = experiment.evaluate_grouped(x, y, digests, subjects, rating_max=5, check_live=live)
        self.assertEqual(live.call_count, 17)
        self.assertEqual(result["recorded_development_subjects"], 45)
        self.assertEqual(result["overlapping_recorded_subjects_per_fold"], 0)
        self.assertEqual(result["outer_repeats"], 3)
        self.assertEqual(sum(result["nested_selected_alpha_counts"].values()), 15)
        self.assertEqual(result["outer_cv"]["nested_ridge"]["n_photos_per_repeat"], 90)
        self.assertLess(
            result["outer_cv"]["nested_ridge"]["mae"], result["outer_cv"]["train_mean"]["mae"]
        )
        self.assertIsNone(result["outer_cv"]["train_mean"]["spearman"])
        self.assertFalse(result["checkpoint_written"])
        self.assertFalse(result["release_eligible"])
        self.assertFalse(result["independent_test_performed"])
        self.assertFalse(result["consumer_enabled"])

    def test_independent_of_input_order(self):
        x, y, digests, subjects = fixture()
        a = experiment.evaluate_grouped(
            x, y, digests, subjects, rating_max=5, check_live=lambda: None
        )
        ix = np.random.default_rng(99).permutation(len(y))
        b = experiment.evaluate_grouped(
            x[ix],
            y[ix],
            [digests[i] for i in ix],
            [subjects[i] for i in ix],
            rating_max=5,
            check_live=lambda: None,
        )
        self.assertEqual(a, b)

    def test_penalty_selection_does_not_see_outer_held_subjects(self):
        x, y, digests, subjects = fixture()
        order = sorted(range(len(digests)), key=digests.__getitem__)
        canonical_subjects = [subjects[i] for i in order]
        canonical_x, canonical_y = x[order], y[order]
        outer = grouped_folds(canonical_subjects, 5, seed=42, repeats=3)
        selected = []

        def checked_curve(tx, ty, inner_subjects, **kwargs):
            if len(selected) < len(outer):
                train, held = outer[len(selected)]
                self.assertTrue(np.array_equal(tx, canonical_x[train]))
                self.assertTrue(np.array_equal(ty, canonical_y[train]))
                self.assertEqual(inner_subjects, [canonical_subjects[i] for i in train])
                self.assertFalse(set(inner_subjects) & {canonical_subjects[i] for i in held})
            else:
                self.assertEqual(len(tx), len(x))
                self.assertEqual(kwargs["repeats"], 3)
            selected.append(len(tx))
            return {1.0: 0.1, 100.0: 0.3}

        with patch.object(experiment, "cv_curve", side_effect=checked_curve):
            result = experiment.evaluate_grouped(
                x, y, digests, subjects, rating_max=5, check_live=lambda: None
            )
        self.assertEqual(len(selected), 16)
        self.assertEqual(result["nested_selected_alpha_counts"], {"1.0": 15})
        self.assertEqual(result["suggested_full_development_alpha"], 1.0)

    def test_withdrawal_stops_before_next_fit(self):
        x, y, digests, subjects = fixture()
        live = Mock(side_effect=[None, ValueError("withdrawn")])
        with (
            patch.object(experiment, "cv_curve", wraps=experiment.cv_curve) as curve,
            self.assertRaisesRegex(ValueError, "withdrawn"),
        ):
            experiment.evaluate_grouped(x, y, digests, subjects, rating_max=5, check_live=live)
        self.assertEqual(curve.call_count, 1)

    def test_rejects_fewer_distinct_subjects_or_duplicate_digests(self):
        x, y, digests, subjects = fixture()
        with self.assertRaisesRegex(ValueError, "30 valid subjects"):
            experiment.evaluate_grouped(
                x, y, digests, ["same"] * len(y), rating_max=5, check_live=lambda: None
            )
        digests[0] = digests[1]
        with self.assertRaisesRegex(ValueError, "distinct photos"):
            experiment.evaluate_grouped(
                x, y, digests, subjects, rating_max=5, check_live=lambda: None
            )

    def test_out_of_scale_labels_fail_before_fitting(self):
        x, y, digests, subjects = fixture()
        y[0] = 5.5
        with self.assertRaises(ValueError):
            experiment.evaluate_grouped(
                x, y, digests, subjects, rating_max=5, check_live=lambda: None
            )


if __name__ == "__main__":
    unittest.main()
