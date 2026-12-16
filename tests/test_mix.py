"""Private-data-free reference, Live and listening tests."""

import base64
import gzip
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf

from openmix.audition import audition
from openmix.live_set import DEVICES, shape
from openmix.reference import compare, profile
from openmix.shape import infer, settings


def template():
    """Only the controls the adapter touches, with sentinel non-device state."""
    root = ET.Element("Ableton", MinorVersion="12.0")
    doc = ET.SubElement(root, "LiveSet")
    group = ET.SubElement(ET.SubElement(doc, "Tracks"), "GroupTrack", Id="23")
    ET.SubElement(ET.SubElement(group, "Name"), "EffectiveName", Value="Keys")
    ET.SubElement(group, "MidiClip", Time="8")

    def add(parent, key, value="0"):
        for tag in key.split("/"):
            nxt = parent.find(tag)
            parent = nxt if nxt is not None else ET.SubElement(parent, tag)
        parent.set("Value", value)

    def slots(track, tags):
        ds = ET.SubElement(
            ET.SubElement(ET.SubElement(track, "DeviceChain"), "DeviceChain"), "Devices"
        )
        params = {
            "Eq8": "GlobalGain Scale",
            "Compressor2": "Threshold Ratio Attack Release Gain GainCompensation DryWet Knee Model SideListen AutoReleaseControlOnOff SideChainEq_On SideChain/OnOff",
            "Reverb": "MixDirect PreDelay DecayTime RoomSize ShelfHiFreq ShelfHighOn ShelfLowOn ShelfLoFreq FreezeOn",
        }
        for kind in tags:
            dev = ET.SubElement(ds, kind)
            add(dev, "UserName", "")
            add(dev, "On/Manual", "false")
            for key in params[kind].split():
                add(dev, key + "/Manual")
            if kind == "Eq8":
                add(dev, "Mode")
                add(dev, "AuditionOnOff", "false")
                for i in range(8):
                    for key in ("IsOn", "Mode", "Freq", "Gain", "Q"):
                        add(dev, f"Bands.{i}/ParameterA/{key}/Manual")

    slots(group, ["Eq8", "Compressor2", "Reverb"])
    slots(ET.SubElement(doc, "MainTrack"), ["Compressor2"])
    return root


class MixTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.a = self.folder / "input.wav"
        self.b = self.folder / "reference.wav"
        self.src = self.folder / "input.als"
        self.out = self.folder / "copy.als"
        self.ab = self.folder / "ab"
        self.rate = 32000
        self.x = np.random.default_rng(42).normal(0, 0.04, (self.rate * 4, 2))
        sf.write(self.a, self.x, self.rate, subtype="FLOAT")
        sf.write(self.b, self.x * 0.25, self.rate, subtype="FLOAT")
        self.src.write_bytes(gzip.compress(ET.tostring(template())))

    def test_gain_invariance(self):
        r = compare(self.a, self.b)
        self.assertAlmostEqual(r["reference_minus_mix"]["lufs"], -12.0412, places=3)
        self.assertLess(r["mean_absolute_band_delta_db"], 0.001)
        self.assertAlmostEqual(r["reference_minus_mix"]["crest_db"], 0)
        json.dumps(r, allow_nan=False)

    def test_different_rates_ranges_and_spectral_direction(self):
        for path, rate, boost in [(self.a, 44100, 0.1), (self.b, 48000, 0.2)]:
            times = np.arange(3 * rate) / rate
            tone = 0.2 * np.sin(2 * np.pi * 240 * times) + boost * np.sin(
                2 * np.pi * 3000 * times
            )
            sf.write(path, np.stack([tone, -tone], axis=1), rate)
        r = compare(self.a, self.b, 0.5, 1.5, 1)
        self.assertAlmostEqual(r["mix"]["correlation"], -1, places=4)
        delta = r["reference_minus_mix"]["band_share_db"]
        self.assertGreater(delta["presence"], 3)
        self.assertLess(delta["low_mid"], 0)
        self.assertIsNone(delta["air"])
        self.assertEqual(r["reference"]["start_seconds"], 1.5)
        self.assertGreater(
            settings("clean", r)["eq"][2][2],
            settings("clean", compare(self.b, self.a))["eq"][2][2],
        )

    def test_invalid_audio(self):
        for data in (self.x[:, 0], self.x * 0, np.full_like(self.x, np.nan)):
            sf.write(self.b, data, self.rate, subtype="FLOAT")
            with self.assertRaises(ValueError):
                profile(self.b)
        for t in (float("nan"), -1, 3.8):
            with self.assertRaises(ValueError):
                profile(self.a, t, 1)

    def test_copy_and_preview(self):
        saved = self.src.read_bytes()
        plan = shape(self.src, self.a, self.b)
        self.assertIsNone(plan["output"])
        self.assertFalse(self.out.exists())
        self.assertEqual(plan["groups"]["Keys"]["role"], "piano")
        shape(self.src, self.a, self.b, self.out, ["Keys=texture"], True)
        doc = ET.fromstring(gzip.decompress(self.out.read_bytes())).find("LiveSet")
        group = doc.find("Tracks/GroupTrack")
        self.assertEqual(group.find("MidiClip").get("Time"), "8")
        eq, comp, room = group.find(DEVICES)
        self.assertTrue(
            all(
                node.find("On/Manual").get("Value") == "true"
                for node in (eq, comp, room, doc.find("MainTrack/" + DEVICES)[0])
            )
        )
        self.assertEqual(eq.find("Bands.3/ParameterA/Mode/Manual").get("Value"), "6")
        self.assertGreater(float(room.find("MixDirect/Manual").get("Value")), 0.15)
        self.assertGreater(float(comp.find("Ratio/Manual").get("Value")), 1)
        self.assertEqual(self.src.read_bytes(), saved)
        for dest in (self.src, self.out):
            with self.assertRaises(FileExistsError):
                shape(self.src, self.a, self.b, dest)

    def test_reject_unsafe_live_edits(self):
        for case in ("active", "automation", "missing", "frozen", "version"):
            with self.subTest(case=case):
                root = template()
                eq = root.find(".//Eq8")
                if case == "active":
                    eq.find("On/Manual").set("Value", "true")
                elif case == "automation":
                    ET.SubElement(eq, "AutomationTarget", Id="45")
                    ET.SubElement(root.find("LiveSet"), "PointeeId", Value="45")
                elif case == "missing":
                    eq.tag = "Other"
                elif case == "frozen":
                    ET.SubElement(root.find(".//GroupTrack"), "Freeze", Value="true")
                else:
                    root.set("MinorVersion", "11.0")
                self.src.write_bytes(gzip.compress(ET.tostring(root)))
                with self.assertRaises(ValueError):
                    shape(self.src, self.a, self.b, self.out)
                self.assertFalse(self.out.exists())

    def test_role_guards(self):
        self.assertIsNone(infer("Bass Drum"))
        self.assertIsNone(infer("Database"))
        self.assertEqual(infer("A-ACOUSTIC_01"), "acoustic")
        for roles in [
            ["Keys=skip"],
            ["Unknown=lead"],
            ["Keys=xyz"],
            ["Keys=piano", "Keys=bass"],
        ]:
            with self.assertRaises(ValueError):
                shape(self.src, self.a, self.b, self.out, roles)
        with self.assertRaises(ValueError):
            shape(self.src, self.a, self.b, self.folder / "other" / "out.als")

    def test_multiple_pairs_and_player_data(self):
        self.x[2 * self.rate :] *= 0.05
        sf.write(self.a, self.x, self.rate)
        report = audition(self.a, self.b, self.ab, 1, starts=[0, 2.5], player=True)
        a, _ = sf.read(self.ab / "A.wav")
        b, _ = sf.read(self.ab / "B.wav")
        reel, _ = sf.read(self.ab / "AB.wav")
        self.assertEqual(len(reel), 7 * self.rate)
        meter = pyln.Meter(self.rate)
        for i, s in enumerate(report["sections"]):
            self.assertEqual(s["b_start_seconds"], 2 + 4 * i)
            block = slice(i * self.rate, (i + 1) * self.rate)
            self.assertAlmostEqual(
                meter.integrated_loudness(a[block]),
                meter.integrated_loudness(b[block]),
                places=3,
            )
            np.testing.assert_array_equal(
                reel[4 * i * self.rate : (4 * i + 1) * self.rate], a[block]
            )
        html = (self.ab / "index.html").read_text()
        self.assertNotIn(str(self.folder), html)
        sources = json.loads(html.split("audio=", 1)[1].split(";")[0])
        for track, encoded in zip((a, b), sources, strict=True):
            np.testing.assert_array_equal(
                track.ravel(), np.frombuffer(base64.b64decode(encoded), dtype="<f4")
            )

    def test_integrated_reference(self):
        target = self.folder / "target.wav"
        sf.write(target, self.x * np.array([1, -1]), self.rate)
        r = audition(
            self.a, self.b, self.ab, 1, starts=[1], player=True, reference=target
        )
        self.assertEqual(r["full_renders"]["A"]["mix"]["duration_seconds"], 4)
        self.assertLess(r["full_renders"]["B"]["mean_absolute_band_delta_db"], 0.001)
        self.assertEqual(r, json.loads((self.ab / "sections.json").read_text()))

    def test_automatic_selection(self):
        self.x[: self.rate] = 0
        self.x[3 * self.rate :] = 0
        sf.write(self.a, self.x, self.rate)
        r = audition(self.a, self.b, self.ab, 1, auto=2)
        self.assertEqual([s["start_seconds"] for s in r["sections"]], [1, 2])

    def test_failure_leaves_no_partial_reel(self):
        self.x[2 * self.rate :] = 0
        sf.write(self.b, self.x, self.rate)
        for kw in (
            {"starts": [0, 2]},
            {"starts": [-1]},
            {"auto": 8},
            {"auto": 2, "starts": [1]},
        ):
            with self.assertRaises(ValueError):
                audition(self.a, self.b, self.ab, 1, **kw)
            self.assertFalse(self.ab.exists())
