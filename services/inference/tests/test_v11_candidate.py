"""Synthetic mathematical and codec tests; no private study profiles."""

import hashlib
import unittest
from dataclasses import replace
from unittest.mock import Mock

import numpy as np
from aevyra_inference.v11_candidate import DIMENSION, fit, load, pack
from aevyra_inference.v11_experiment import calibrate_v1, forecast
from aevyra_inference.v11_predictor import GainPredictor


def fixture():
    rng = np.random.default_rng(72)
    features = rng.normal(size=(60, DIMENSION))
    features /= np.linalg.norm(features, axis=1, keepdims=True)
    labels = np.linspace(1, 5, 60)
    raw = 0.6 * labels + rng.normal(0, 0.1, 60)
    digests = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(60)]
    held = rng.normal(size=(4, DIMENSION))
    held /= np.linalg.norm(held, axis=1, keepdims=True)
    return features, labels, raw, digests, held, np.asarray([1.2, 3.4, 2.6, 4.5])


class CandidateTests(unittest.TestCase):
    def test_frozen_recipe_matches_reviewed_experiment(self):
        x, labels, raw, digests, held, held_raw = fixture()
        candidate = fit(x, labels, raw, digests)
        target = 1 + 1.5 * (labels - 1)
        old = calibrate_v1(raw, target, held_raw)["v1_affine"]
        new = forecast(x, target, held, 1.0, (0.1,))[:, 0]
        np.testing.assert_allclose(candidate.predict_raw(held, held_raw), 0.5 * (old + new))
        np.testing.assert_allclose(
            candidate.predict(held, held_raw), np.clip(0.5 * (old + new), 1, 7)
        )

    def test_canonical_order_round_trip_and_tamper(self):
        x, labels, raw, digests, held, held_raw = fixture()
        candidate = fit(x, labels, raw, digests)
        blob = pack(candidate)
        pin = hashlib.sha256(blob).hexdigest()
        restored = load(blob, pin)
        np.testing.assert_array_equal(
            restored.predict(held, held_raw), candidate.predict(held, held_raw)
        )
        self.assertFalse(restored.support.flags.writeable)
        result = fit(x[::-1], labels[::-1], raw[::-1], digests[::-1])
        self.assertEqual(pack(result), blob)
        with self.assertRaises(ValueError):
            load(blob[:-1], pin)
        mutated = blob[:-1] + bytes([blob[-1] ^ 1])
        with self.assertRaises(ValueError):
            load(mutated, pin)
        with self.assertRaises(ValueError):
            load(blob, "0" * 64)

    def test_gain_round_trip_matches_centered_blend_and_rejects_version_swap(self):
        x, labels, raw, digests, held, held_raw = fixture()
        labels = 1 + 0.7 * (labels - 1)
        legacy = fit(x, labels, raw, digests)
        scaled = replace(legacy, gain_125=True)
        payload = pack(scaled)
        pin = hashlib.sha256(payload).hexdigest()
        self.assertNotEqual(payload, pack(legacy))
        self.assertNotEqual(legacy.version, scaled.version)
        with self.assertRaisesRegex(ValueError, "version"):
            load(payload, pin, expected_version=legacy.version)
        with self.assertRaises(ValueError):
            load(pack(legacy), pin)
        restored = load(payload, pin, expected_version=scaled.version)
        self.assertEqual(pack(restored), payload)
        center = 1 + 1.5 * (labels.mean() - 1)
        held_raw[[0, -1]] = [-20, 20]
        expected = center + 1.25 * (legacy.predict_raw(held, held_raw) - center)
        np.testing.assert_allclose(restored.predict_raw(held, held_raw), expected)
        np.testing.assert_allclose(restored.predict(held, held_raw), np.clip(expected, 1, 7))

    def test_single_photo_raw_parity_and_live_checks(self):
        x, labels, raw, digests, held, held_raw = fixture()
        original = fit(x, labels, raw, digests)
        candidate = replace(original, gain_125=True)
        held_raw[[0, -1]] = [-20, 20]
        expected = candidate.predict_raw(held, held_raw)
        self.assertLess(expected[0], 1)
        self.assertGreater(expected[-1], 7)
        embed = Mock(side_effect=list(held * 3))
        head = Mock(side_effect=list(held_raw))
        live = Mock()
        predictor = GainPredictor(embed, head, candidate, live)
        actual = [predictor.predict(b"generated") for _ in held]
        np.testing.assert_allclose(actual, expected)
        self.assertEqual(embed.call_count, len(held))
        self.assertEqual(live.call_count, 2 * len(held))
        np.testing.assert_array_equal(head.call_args_list[0].args[0], held[0] * 3)
        with self.assertRaisesRegex(ValueError, "G125"):
            replace(predictor, candidate=original).predict(b"generated")
        with self.assertRaisesRegex(ValueError, "embedding"):
            replace(predictor, embedding=lambda _: np.zeros(DIMENSION)).predict(b"generated")
        revoked = Mock(side_effect=[None, ValueError("expired")])
        with self.assertRaisesRegex(ValueError, "expired"):
            GainPredictor(lambda _: held[0], lambda _: 3, candidate, revoked).predict(b"generated")

    def test_invalid_material_is_rejected(self):
        x, labels, raw, digests, held, held_raw = fixture()
        with self.assertRaises(ValueError):
            fit(x * 2, labels, raw, digests)
        with self.assertRaises(ValueError):
            fit(x, labels + 3, raw, digests)
        with self.assertRaises(ValueError):
            fit(x, labels, raw, [digests[0]] * len(digests))
        with self.assertRaises(ValueError):
            fit(x, labels, np.full(len(raw), np.nan), digests)
        with self.assertRaises(ValueError):
            fit(x, labels, raw, digests).predict(held, held_raw[:-1])


if __name__ == "__main__":
    unittest.main()
