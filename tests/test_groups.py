"""Group analysis and Live integration using only generated signals."""

import gzip
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import soundfile as sf
from test_mix import template

from openmix.groups import analyze, resolve
from openmix.live_set import shape


class GroupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "stems"
        self.folder.mkdir()
        self.rate = 32000
        self.t = np.arange(4 * self.rate) / self.rate
        self.tone = 0.1 * np.sin(2 * np.pi * 250 * self.t)
        self.audio = np.column_stack((self.tone, self.tone))
        self.mix = self.root / "mix.wav"
        self.src = self.root / "source.als"
        self.out = self.root / "copy.als"
        sf.write(self.mix, self.audio, self.rate, subtype="FLOAT")

    def write(self, name, audio, rate=None):
        path = self.folder / (name + ".wav")
        sf.write(path, audio, rate or self.rate, subtype="FLOAT")
        return path

    def save(self, gain, automated=False):
        root = template()
        chain = root.find(".//GroupTrack/DeviceChain")
        volume = ET.SubElement(ET.SubElement(chain, "Mixer"), "Volume")
        ET.SubElement(volume, "Manual", Value=str(gain))
        if automated:
            ET.SubElement(volume, "AutomationTarget", Id="123")
            ET.SubElement(root.find("LiveSet"), "PointeeId", Value="123")
        self.src.write_bytes(gzip.compress(ET.tostring(root)))

    def test_activity_dynamics_and_polarity(self):
        x = self.audio * [1, -1]
        x[2 * self.rate :] *= 0.001
        self.write("Keys", x)
        report = analyze(self.folder)
        json.dumps(report, allow_nan=False)
        item = report["groups"]["Keys"]
        self.assertAlmostEqual(item["active_seconds"], 2)
        self.assertAlmostEqual(item["active_rms_dbfs"]["p75"], -23.01, places=2)
        self.assertAlmostEqual(item["typical_crest_db"], 3.01, places=2)
        self.assertAlmostEqual(item["side_fraction"], 1)
        self.assertAlmostEqual(item["correlation"], -1)
        self.assertAlmostEqual(item["band_share_db"]["low_mid"], 0, places=4)

    def test_overlap_only_in_simultaneous_windows(self):
        first = self.audio.copy()
        first[2 * self.rate :] = 0
        self.write("Alpha", first)
        self.write("Bravo", first * 0.5)
        self.write("Charlie", self.audio - first)
        (pair,) = analyze(self.folder)["pairs"]
        self.assertEqual((pair["first"], pair["second"]), ("Alpha", "Bravo"))
        self.assertEqual(pair["strongest_band"], "low_mid")
        self.assertAlmostEqual(pair["overlap"], 0.4)
        self.assertAlmostEqual(pair["seconds"], 2)

    def test_distinct_bands_and_single_channel(self):
        high = np.sin(2 * np.pi * 3000 * self.t)
        self.write("High", np.column_stack((high * 0.1, high * 0)))
        self.write("Low", self.audio)
        report = analyze(self.folder)
        self.assertIsNone(report["groups"]["High"]["correlation"])
        self.assertLess(report["pairs"][0]["overlap"], 1e-6)

    def test_names_and_reused_files(self):
        p = self.write("Set Café", self.audio)
        self.assertEqual(
            resolve(self.folder, "Set ", ["CAFE\u0301"]), {"CAFE\u0301": p}
        )
        with self.assertRaisesRegex(ValueError, "Missing"):
            resolve(self.folder, "Set ", ["Caf"])
        alias = self.folder / "Set Keys.wav"
        alias.hardlink_to(p)
        with self.assertRaisesRegex(ValueError, "same render"):
            resolve(self.folder, "Set ")
        (self.folder / "Set Café.aif").touch()
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            resolve(self.folder, "Set ")

    def test_alignment_and_bad_signals(self):
        for x, rate in [
            (self.audio, 44100),
            (self.audio[:-1], self.rate),
            (self.tone, self.rate),
            (self.audio * 0, self.rate),
            (self.audio * np.nan, self.rate),
            (self.audio * (self.t < 0.8)[:, None], self.rate),
        ]:
            p = self.write("Keys", x, rate)
            with self.assertRaises(ValueError):
                analyze(self.folder, mix=self.mix)
        with self.assertRaisesRegex(ValueError, "own group"):
            analyze(self.folder, mix=p)

    def test_fader_compensation_and_written_threshold(self):
        self.save(1)
        legacy = shape(self.src, self.mix, self.mix)
        self.assertIsNone(legacy["group_analysis"])
        self.write("Set Keys", self.audio)

        def plan(out=None):
            return shape(
                self.src, self.mix, self.mix, out, stems=self.folder, stem_prefix="Set "
            )["groups"]["Keys"]

        first = plan()
        self.assertNotEqual(first["compressor"], legacy["groups"]["Keys"]["compressor"])
        self.assertEqual(first["eq"][2][2], 0)
        self.write("Set Keys", self.audio * 0.5)
        quieter = plan()
        self.assertLess(
            quieter["compressor"]["threshold_db"], first["compressor"]["threshold_db"]
        )
        self.save(0.5)
        adjusted = plan(self.out)
        self.assertEqual(first["compressor"], adjusted["compressor"])
        doc = ET.fromstring(gzip.decompress(self.out.read_bytes()))
        threshold = float(doc.find(".//Compressor2/Threshold/Manual").get("Value"))
        self.assertAlmostEqual(
            20 * np.log10(threshold), first["compressor"]["threshold_db"]
        )

    def test_same_role_responds_to_width_and_transients(self):
        self.save(1)
        self.write("Keys", self.audio)

        def plan():
            return shape(self.src, self.mix, self.mix, stems=self.folder)["groups"][
                "Keys"
            ]

        mono = plan()
        wide = self.audio * [1, -1]
        wide[::500] *= 7
        self.write("Keys", wide)
        changed = plan()
        self.assertLess(changed["reverb"]["wet_percent"], mono["reverb"]["wet_percent"])
        for field in ("attack_ms", "ratio"):
            self.assertGreater(changed["compressor"][field], mono["compressor"][field])

    def test_input_guards_precede_copy(self):
        self.write("Keys", self.audio)
        for gain, automated in [(0, False), (1, True), ("nan", False)]:
            self.save(gain, automated)
            with self.assertRaisesRegex(ValueError, "fader"):
                shape(self.src, self.mix, self.mix, self.out, stems=self.folder)
        self.save(1)
        with self.assertRaisesRegex(ValueError, "requires"):
            shape(self.src, self.mix, self.mix, self.out, stem_prefix="Set ")
        with self.assertRaises(ValueError):
            shape(
                self.src,
                self.mix,
                self.mix,
                self.out,
                stems=self.folder,
                stem_prefix="Set ",
            )
        self.assertFalse(self.out.exists())
