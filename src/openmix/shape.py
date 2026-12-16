"""Plan conservative, role-dependent Live processing from stereo measurements."""

import re
from bisect import bisect_right
from dataclasses import dataclass

from .reference import BANDS, EDGES


@dataclass(frozen=True)
class Voice:
    highpass: int
    cut_hz: int
    cut_db: float
    focus_hz: int
    threshold_db: float
    ratio: float
    attack_ms: int
    release_ms: int
    depth: str


VOICES = {
    "acoustic": Voice(63, 285, -1.6, 3200, -29, 2, 28, 140, "near"),
    "clean": Voice(72, 320, -1.4, 2500, -29, 1.95, 24, 155, "near"),
    "lead": Voice(90, 310, -2.3, 2100, -26, 1.65, 20, 125, "near"),
    "rhythm": Voice(72, 205, -1.9, 1850, -27, 1.7, 22, 145, "middle"),
    "piano": Voice(40, 245, -1.2, 3100, -25, 1.6, 34, 210, "middle"),
    "texture": Voice(120, 890, -2.7, 1750, -29, 2, 14, 220, "far"),
    "vocal": Voice(75, 265, -1.2, 2900, -24, 2.2, 19, 110, "near"),
    "drums": Voice(29, 320, -1.1, 3600, -21, 1.6, 32, 115, "middle"),
    "bass": Voice(30, 240, -1.2, 1200, -25, 2, 28, 145, "dry"),
}
# pre-delay, decay, room size, high damping frequency, dry/wet percentage
ROOMS = {
    "near": (32, 910, 28, 5700, 7),
    "middle": (17, 1320, 44, 4700, 10),
    "far": (7, 2300, 70, 3300, 21),
    "dry": (20, 600, 20, 3500, 0),
}
ALIASES = {
    "acoustic": ("akustik", "acoustic"),
    "clean": ("clean",),
    "lead": ("lead", "solo"),
    "rhythm": ("drive", "rhythm", "rhythmus", "distorted"),
    "piano": ("piano", "keys", "klavier"),
    "texture": ("fx", "effect", "pad", "texture", "ambient"),
    "vocal": ("vocals", "vocal", "vox", "gesang"),
    "drums": ("drums", "drum", "schlagzeug"),
    "bass": ("bass",),
}


def infer(name):
    tokens = set(re.findall(r"[^\W_]+", name.casefold()))
    matches = [
        role for role, aliases in ALIASES.items() if tokens.intersection(aliases)
    ]
    return matches[0] if len(matches) == 1 else None


def bound(x, low, high):
    return round(max(low, min(high, x)), 3)


def settings(role, analysis):
    """Use a bounded fraction of the mix-wide difference on each group."""
    v = VOICES[role]
    delta = analysis["reference_minus_mix"]
    bands = delta["band_share_db"]

    def correction(band, factor):
        return bound((bands[band] or 0) * factor, -1.5, 1.5)

    cut_band = "body" if v.cut_hz >= 350 else "low_mid"
    focus_band = "presence" if v.focus_hz >= 1800 else "mid"
    weight = 0.55 if role in ("piano", "texture", "bass") else 1
    eq = [
        ("highpass", v.highpass, 0, 0.71),
        ("bell", v.cut_hz, bound(v.cut_db + correction(cut_band, 0.45), -3.5, 0), 1.25),
        (
            "bell",
            v.focus_hz,
            round(weight * (0.6 + correction(focus_band, 0.44)), 3),
            0.87,
        ),
    ]
    if role == "texture":
        eq.append(("lowpass", 3600, 0, 0.71))
    elif role not in ("bass", "rhythm", "lead"):
        eq.append(("shelf", 6800, round(weight * correction("high", 0.5), 3), 0.71))
    # A higher crest in the source calls for slightly stronger compression.
    extra = bound(-delta["crest_db"] * 0.1, -0.28, 0.32)
    ratio = bound(v.ratio + extra, 1.25, 2.6)
    trim = bound(analysis["mix"]["lufs"] + 23, -5, 5)
    compressor = {
        "threshold_db": v.threshold_db + trim,
        "ratio": ratio,
        "attack_ms": v.attack_ms,
        "release_ms": v.release_ms,
        "output_db": round(2.4 * (1 - 1 / ratio), 2),
    }
    pre, decay, size, damping, wet = ROOMS[v.depth]
    wet = wet * (1 + bound(delta["side_fraction"] * 2, -0.18, 0.18))
    if role == "piano":
        wet *= 0.7
    return {
        "role": role,
        "eq": eq,
        "compressor": compressor,
        "reverb": {
            "depth": v.depth,
            "predelay_ms": pre,
            "decay_ms": decay,
            "size": size,
            "damping_hz": damping,
            "wet_percent": round(wet, 2),
        },
    }


def main_settings(analysis):
    delta = analysis["reference_minus_mix"]
    return {
        "threshold_db": bound(analysis["mix"]["lufs"] + 4, -28, -12),
        "ratio": bound(1.35 - delta["crest_db"] * 0.05, 1.15, 1.55),
        "attack_ms": 32,
        "release_ms": 175,
        "output_db": bound(
            min(0.5, -3 - analysis["mix"]["sample_peak_dbfs"]), -12, 0.5
        ),
    }


def personalize(plan, stem, fader_db):
    """Refine the role plan using an isolated, dry post-fader group print."""
    voice = VOICES[plan["role"]]
    shares = stem["band_share_db"]
    # Bells have finite bandwidth. Back off when little energy is available.
    eq = plan["eq"]
    for index in range(1, len(eq)):
        kind, hz, db, q = eq[index]
        if kind == "lowpass":
            continue
        band = BANDS[bisect_right(EDGES, hz) - 1]
        share = shares[band]
        if share < -55:
            db = 0
        elif index == 1:
            db *= bound(1 + 0.045 * (share + 5), 0.30, 1.20)
        elif kind == "shelf":
            db *= bound((share + 55) / 20, 0, 1.15)
        else:
            db *= bound(1 - 0.034 * (share + 15), 0.62, 1.22)
        eq[index] = (kind, hz, bound(db, -3.5, 2.5), q)

    comp = plan["compressor"]
    # The compressor sits before the group fader. Recover the estimated
    # input level, keeping static trims separate from instrument dynamics.
    input_db = stem["active_rms_dbfs"]["p75"] - fader_db
    crest = stem["typical_crest_db"]
    comp["threshold_db"] = bound(
        0.76 * input_db + 0.24 * voice.threshold_db - 0.8, -48, -8
    )
    comp["ratio"] = bound(
        comp["ratio"] + bound(0.09 * (crest - 10), -0.38, 0.35), 1.2, 2.65
    )
    comp["attack_ms"] = bound(voice.attack_ms + bound((crest - 11) * 1.4, -7, 7), 8, 42)
    comp["output_db"] = round(2.4 * (1 - 1 / comp["ratio"]), 2)
    room = plan["reverb"]
    # Add less diffuse energy to an already wide recording.
    room["wet_percent"] = round(
        room["wet_percent"]
        * bound(1 + 0.85 * (0.10 - stem["side_fraction"]), 0.65, 1.1),
        2,
    )
    plan["measurement"] = {
        "file": stem["file"],
        "fader_db": round(fader_db, 3),
        "estimated_input_p75_dbfs": round(input_db, 3),
    }
    return plan
