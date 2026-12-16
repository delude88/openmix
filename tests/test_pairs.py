"""Full-song scans with generated, sample-synchronous clips."""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from openmix.pairs import scan


class PairTests(unittest.TestCase):
    rate = 16000

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rng = np.random.default_rng(42)
        self.x = self.rng.normal(0, 0.1, self.rate * 5)

    def write(self, name, data, rate=None):
        path = self.root / (name + ".wav")
        sf.write(path, data, rate or self.rate, subtype="FLOAT")
        return path

    def test_find_shared_source(self):
        a = self.write("a", self.x)
        b = self.write("b", np.roll(self.x, 12) * 0.15)
        c = self.write("c", self.rng.normal(0, 0.1, len(self.x)))
        result = scan([a, b, c], True)
        json.dumps(result, allow_nan=False)
        self.assertEqual(len(result["pairs"]), 3)
        ab, ac, bc = result["pairs"]
        self.assertEqual(ab["full"]["assessment"], "consistent")
        self.assertEqual(ab["full"]["median_ms"], 0.75)
        self.assertEqual(ab["measurements"][0]["full"][0], 12)
        self.assertEqual(ab["mid"]["windows"], 5)
        self.assertEqual(ac["full"]["assessment"], "weak_match")
        self.assertEqual(bc["low"]["windows"], 0)

    def test_negative_lag_and_polarity(self):
        a = self.write("a", self.x)
        b = self.write("b", -np.roll(self.x, -7))
        pair = scan([a, b])["pairs"][0]
        self.assertNotIn("measurements", pair)
        self.assertEqual(pair["full"]["assessment"], "check_polarity")
        self.assertEqual(pair["full"]["lag_samples_p10_median_p90"], [-7] * 3)

    def test_variable_and_disjoint(self):
        a = self.write("a", self.x)
        b = self.write(
            "b",
            np.concatenate(
                [
                    np.roll(z, n)
                    for z, n in zip(np.split(self.x, 5), [0, 12, 24, 36, 48])
                ]
            ),
        )
        c = self.write("c", np.zeros_like(self.x))
        ab, ac, _ = scan([a, b, c])["pairs"]
        self.assertEqual(ab["full"]["assessment"], "variable")
        self.assertEqual(ac["full"]["assessment"], "no_overlap")

    def test_window_gate(self):
        x = self.x.copy()
        x[: 3 * self.rate] *= 0.001
        ab = scan([self.write("a", self.x), self.write("b", x)], True)["pairs"][0]
        self.assertEqual(ab["full"]["assessment"], "short_overlap")
        self.assertEqual([row["second"] for row in ab["measurements"]], [3, 4])

    def test_input_validation(self):
        a = self.write("a", self.x)
        for b in (
            a,
            self.write("b", self.x[1:]),
            self.write("c", self.x, 8000),
            self.write("d", np.column_stack([self.x] * 2)),
            self.write("e", self.x * np.nan),
        ):
            with self.assertRaises(ValueError):
                scan([a, b])
