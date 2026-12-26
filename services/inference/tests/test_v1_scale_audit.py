"""Synthetic regression tests: no private scores or model weights required."""

import unittest

import numpy as np
from aevyra_inference.v1_scale_audit import audit_scores, study_to_v1


class ScaleAuditTests(unittest.TestCase):
    def test_endpoint_preserving_conversion(self):
        np.testing.assert_allclose(study_to_v1([1, 2, 3, 4, 5]), [1, 2.5, 4, 5.5, 7])

    def test_5_point_bug_can_bias_scores_without_reversing_rank(self):
        human = np.linspace(1, 5, 90)
        report = audit_scores(human, human)
        self.assertAlmostEqual(report["current_1_to_7"]["bias_predicted_minus_human"], -1)
        self.assertAlmostEqual(report["current_1_to_7"]["spearman"], 1)
        self.assertAlmostEqual(report["hypothesis_raw_is_1_to_5"]["mae"], 0)
        self.assertAlmostEqual(report["hypothesis_raw_is_1_to_5"]["spearman"], 1)
        self.assertFalse(report["hypothesis_is_verified_training_scale"])
        self.assertFalse(report["release_eligible"])

    def test_correct_7_point_output_needs_no_mapping(self):
        human = np.linspace(1, 5, 90)
        report = audit_scores(study_to_v1(human), human)
        self.assertAlmostEqual(report["current_1_to_7"]["mae"], 0)
        self.assertGreater(report["hypothesis_raw_is_1_to_5"]["mae"], 0)

    def test_reversed_ranking_not_fixed_by_scale_conversion(self):
        human = np.linspace(1, 5, 90)
        report = audit_scores(human[::-1], human)
        self.assertAlmostEqual(report["current_1_to_7"]["spearman"], -1)
        self.assertAlmostEqual(report["hypothesis_raw_is_1_to_5"]["spearman"], -1)

    def test_clipping_and_constant_scores(self):
        human = np.linspace(1, 5, 90)
        report = audit_scores(np.linspace(-1, 9, 90), human)
        self.assertGreater(report["raw_v1"]["below_1"], 0)
        self.assertGreater(report["raw_v1"]["above_7"], 0)
        self.assertEqual(report["current_1_to_7"]["min"], 1)
        self.assertEqual(report["current_1_to_7"]["max"], 7)
        constant = audit_scores(np.ones(90) * 3, human)
        self.assertIsNone(constant["current_1_to_7"]["spearman"])
        self.assertIsNone(constant["raw_v1"]["spearman"])

    def test_rejects_wrong_scale_or_shapes(self):
        with self.assertRaises(ValueError):
            audit_scores(np.ones(90), np.ones(90) * 6)
        with self.assertRaises(ValueError):
            audit_scores(np.ones(90), np.ones(89))
        with self.assertRaises(ValueError):
            audit_scores(np.ones(59), np.ones(59))
        with self.assertRaises(ValueError):
            audit_scores(np.ones((90, 1)), np.ones(90))
        with self.assertRaises(ValueError):
            audit_scores(np.ones(90) * np.nan, np.ones(90))


if __name__ == "__main__":
    unittest.main()
