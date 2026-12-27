"""Synthetic development inputs only."""

import hashlib
import json
import unittest

import numpy as np
from aevyra_inference import v11_experiment, v12_experiment

CLIP = v12_experiment.CLIP
DINO = "dinov2-vits14-onnx-v1"


class HumanOnlyTests(unittest.TestCase):
    def setUp(self):
        self.y = np.linspace(1, 5, 30).repeat(2)
        self.subjects = [str(i // 2) for i in range(60)]
        self.hashes = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(60)]

    def test_same_folds_and_human_head_as_original_control(self):
        inputs = self.subjects, self.hashes
        x = self.y[:, None]
        prior = v11_experiment.evaluate(
            {"clip": x}, self.y, -self.y, *inputs, check_live=lambda: None
        )
        run = v12_experiment.evaluate({CLIP: x}, self.y, *inputs, check_live=lambda: None)
        self.assertEqual(run["split_sha256"], prior["split_sha256"])
        for key, value in run["outer_cv"][CLIP].items():
            self.assertAlmostEqual(value, prior["outer_cv"]["v11"][key])
        self.assertFalse(run["legacy_head_used"])
        self.assertFalse(run["checkpoint_written"])
        self.assertFalse(run["release_eligible"])
        self.assertNotIn(self.hashes[0], json.dumps(run, allow_nan=False))
        self.assertNotIn("equal_blend", run["outer_cv"])

    def test_alternate_and_gain_use_only_training_folds(self):
        features = {CLIP: np.ones((60, 2)), DINO: self.y[:, None]}
        # Vary the CLIP features, since constant predictions have no selectable rank.
        features[CLIP][:, 0] = self.y
        run = v12_experiment.evaluate(
            features, self.y, self.subjects, self.hashes, check_live=lambda: None
        )
        self.assertEqual(set(run["development_recipes"]), {CLIP, DINO})
        self.assertIn("equal_blend_125", run["human_quartile_tails"]["high"]["models"])
        self.assertGreater(run["outer_cv"][DINO]["spearman"], 0.98)
        reversed_run = v12_experiment.evaluate(
            {k: v[::-1] for k, v in features.items()},
            self.y[::-1],
            self.subjects[::-1],
            self.hashes[::-1],
            check_live=lambda: None,
        )
        self.assertEqual(run, reversed_run)

    def test_withdrawal_stops_before_fitting(self):
        def stop():
            raise ValueError("withdrawn")

        with self.assertRaisesRegex(ValueError, "withdrawn"):
            v12_experiment.evaluate(
                {CLIP: self.y[:, None]}, self.y, self.subjects, self.hashes, check_live=stop
            )
