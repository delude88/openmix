"""Small synthetic fixtures keep tests reproducible without a DAW or private audio."""

import tempfile
import unittest
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf

from openmix.audition import audition
from openmix.bridge import check_set
from openmix.phase import analyze, measure


class OpenMixTests(unittest.TestCase):
    rate = 16000

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a, self.b = self.root / "a.wav", self.root / "b.wav"
        self.x = np.random.default_rng(128).normal(0, 0.07, 4 * self.rate)

    def test_signed_lag_and_polarity(self):
        for lag in (-37, 0, 20):
            for sign in (-1, 1):
                with self.subTest(lag=lag, sign=sign):
                    result = measure(
                        self.x, sign * np.roll(self.x, lag), self.rate, (250, 1800)
                    )
                    self.assertEqual(result["lag_samples_p10_median_p90"][1], lag)
                    self.assertEqual(result["positive_peaks"], 2 if sign == 1 else 0)

    def test_silence(self):
        self.assertEqual(
            measure(self.x, self.x * 0, self.rate)["status"], "insufficient_signal"
        )

    def test_window_selection(self):
        sf.write(self.a, self.x, self.rate)
        sf.write(self.b, np.roll(self.x, 7), self.rate)
        result = analyze(self.a, self.b, 2, 30)
        self.assertEqual(result["full"]["windows"], 1)
        self.assertEqual(result["full"]["lag_samples_p10_median_p90"][1], 7)
        with self.assertRaises(ValueError):
            analyze(self.a, self.b, 3, 2)

    def test_disallow_downmix_or_resample(self):
        sf.write(self.a, self.x, self.rate)
        for data, rate in (
            (np.column_stack((self.x, self.x)), self.rate),
            (self.x, 44100),
        ):
            sf.write(self.b, data, rate)
            with self.assertRaises(ValueError):
                analyze(self.a, self.b, 0, 2)

    def test_level_matched_pair(self):
        stereo = np.column_stack((self.x, np.roll(self.x, 10)))
        sf.write(self.a, stereo, self.rate)
        sf.write(self.b, stereo * 0.25, self.rate)
        out = self.root / "ab"
        audition(self.a, self.b, out, 2)
        pair, rate = sf.read(out / "AB.wav")
        self.assertEqual(pair.shape, (5 * rate, 2))
        self.assertFalse(pair[rate * 2 : rate * 3].any())
        meter = pyln.Meter(rate)
        self.assertAlmostEqual(
            meter.integrated_loudness(pair[: 2 * rate]),
            meter.integrated_loudness(pair[3 * rate :]),
            places=2,
        )
        self.assertEqual(sf.info(out / "B.wav").subtype, "PCM_24")
        with self.assertRaises(FileExistsError):
            audition(self.a, self.b, out, 2)

    def test_reject_silent_preview(self):
        for p in (self.a, self.b):
            sf.write(p, np.zeros((2 * self.rate, 2)), self.rate)
        with self.assertRaises(ValueError):
            audition(self.a, self.b, self.root / "out", 2)

    def test_live_path_guard(self):
        expected = self.root / "copy.als"
        expected.touch()
        check_set({"file_path": str(expected)}, expected)
        for state in ({}, {"file_path": str(self.root / "original.als")}):
            with self.assertRaises(ValueError):
                check_set(state, expected)
