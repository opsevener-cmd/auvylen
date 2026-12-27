"""Generated embeddings only."""

import hashlib
import unittest

import numpy as np
from aevyra_inference import v11_candidate, v12_candidate
from aevyra_inference.v11_experiment import forecast


class HumanCandidateTests(unittest.TestCase):
    def test_roundtrip_and_fixed_recipe(self):
        x = np.random.default_rng(125).normal(size=(94, 512))
        x /= np.linalg.norm(x, axis=1, keepdims=True)
        train, held = x[:90], x[90:]
        labels = np.linspace(1, 5, 90)
        ids = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(90)]
        raw = v12_candidate.pack(v12_candidate.fit(train, labels, ids))
        reverse = v12_candidate.fit(train[::-1], labels[::-1], ids[::-1])
        self.assertEqual(raw, v12_candidate.pack(reverse))
        pin = hashlib.sha256(raw).hexdigest()
        head = v12_candidate.load(raw, pin)
        y = 1 + 1.5 * (labels - 1)
        expected = forecast(train, y, held, 1.0, (0.1,))[:, 0]
        expected = y.mean() + 1.25 * (expected - y.mean())
        np.testing.assert_allclose(head.predict_raw(held), expected, atol=1e-10)
        np.testing.assert_allclose(head.predict(held), np.clip(expected, 1, 7))
        with self.assertRaises(ValueError):
            v11_candidate.load(raw, pin)
        with self.assertRaises(ValueError):
            v12_candidate.load(raw, "0" * 64)
        with self.assertRaises(ValueError):
            v12_candidate.load(raw[:-1], hashlib.sha256(raw[:-1]).hexdigest())
        with self.assertRaises(ValueError):
            head.predict(held * 2)
        with self.assertRaises(ValueError):
            v12_candidate.fit(train, labels + 1, ids)
        with self.assertRaises(ValueError):
            v12_candidate.fit(train, labels, ids[:89] + ids[:1])
