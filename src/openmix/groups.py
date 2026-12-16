"""Measure group renders independently and locate coincident spectral energy."""

import math
import unicodedata
from itertools import combinations
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy.signal import welch

from .reference import BANDS, EDGES


def _key(name):
    return unicodedata.normalize("NFC", name).casefold()


def resolve(folder: Path, prefix: str, names=None):
    """Match complete names only, so e.g. 'Drive' cannot resolve to 'Lead Drive'."""
    available = {}
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.suffix.lower() not in {
            ".wav",
            ".aiff",
            ".aif",
            ".flac",
        }:
            continue
        if not path.stem.startswith(prefix):
            continue
        name = path.stem[len(prefix) :]
        key = _key(name)
        if not name or key in available:
            raise ValueError(f"Empty or ambiguous group name: {name!r}")
        available[key] = (name, path)
    if names is None:
        names = [name for name, _ in available.values()]
    if not names or len({_key(n) for n in names}) != len(names):
        raise ValueError("Need one uniquely named render per group.")
    missing = [n for n in names if _key(n) not in available]
    if missing:
        raise ValueError(f"Missing group renders: {missing}")
    files = {name: available[_key(name)][1] for name in names}
    if len({(p.stat().st_dev, p.stat().st_ino) for p in files.values()}) != len(files):
        raise ValueError("Multiple groups point to the same render.")
    return files


def _measure(path, rate, frames, step):
    audio, sr = sf.read(path, dtype="float32", always_2d=True)
    if sr != rate or audio.shape != (frames, 2) or not np.isfinite(audio).all():
        raise ValueError(f"Incomplete or invalid stereo samples in {path.name}")
    # Non-overlapping windows retain the common timeline for pair comparisons.
    levels = []
    peaks = []
    spectra = []
    covariance = []
    lengths = []
    for i in range(0, frames, step):
        block = audio[i : i + step].astype(float)
        levels.append(10 * np.log10(max(1.0e-14, np.mean(block**2))))
        peaks.append(20 * np.log10(max(1.0e-7, np.max(np.abs(block)))))
        lengths.append(len(block))
        covariance.append(block.T @ block)
        f, s = welch(block, fs=rate, axis=0, nperseg=min(8192, len(block)), nfft=8192)
        spectra.append(
            np.histogram(f, bins=EDGES, weights=s.sum(axis=1))[0] * (rate / 8192)
        )
    levels = np.asarray(levels)
    lengths = np.array(lengths)
    valid = (levels > -80) & (lengths >= 0.5 * step)
    if not valid.any():
        raise ValueError(f"No usable signal in {path.name}")
    gate = max(-80, float(np.percentile(levels[valid], 95)) - 22)
    active = valid & (levels >= gate)
    seconds = float(lengths[active].sum() / rate)
    if seconds < 1:
        raise ValueError(f"Less than one active second in {path.name}")
    lufs = float(pyln.Meter(rate).integrated_loudness(audio))
    if not math.isfinite(lufs):
        raise ValueError(f"No measurable loudness in {path.name}")
    energy = np.asarray(spectra)
    power = lengths[active] @ energy[active]
    if power.sum() <= 0:
        raise ValueError(f"No audio energy in analysis bands in {path.name}")
    shares = 10 * np.log10(np.maximum(power / power.sum(), 1.0e-12))
    matrix = np.asarray(covariance)[active].sum(axis=0)
    left, right = matrix.diagonal()
    cross = matrix[0, 1]
    percentiles = np.percentile(levels[active], [10, 50, 75, 90])
    report = {
        "file": path.name,
        "lufs": lufs,
        "sample_peak_dbfs": float(max(peaks)),
        "active_seconds": seconds,
        "gate_dbfs": gate,
        "active_rms_dbfs": dict(
            zip(("p10", "p50", "p75", "p90"), percentiles.tolist())
        ),
        "typical_crest_db": float(np.median((np.asarray(peaks) - levels)[active])),
        "side_fraction": float(np.clip(0.5 - cross / (left + right), 0, 1)),
        "correlation": float(np.clip(cross / math.sqrt(left * right), -1, 1))
        if left and right
        else None,
        "band_share_db": dict(zip(BANDS, shares.tolist())),
    }
    # Keep only window summaries for joint analysis, never all stems in memory.
    return report, (active, energy)


def analyze(folder: Path, prefix="", names=None, mix: Path | None = None):
    files = resolve(folder, prefix, names)
    base = sf.info(mix if mix is not None else next(iter(files.values())))
    rate, frames = base.samplerate, base.frames
    if rate < 32000 or frames < rate or base.channels != 2:
        raise ValueError(
            "Need aligned stereo audio at 32 kHz or higher, at least one second long."
        )
    for path in files.values():
        info = sf.info(path)
        if info.channels != 2 or (info.samplerate, info.frames) != (rate, frames):
            raise ValueError(
                f"Group must match stereo layout, sample rate and frames: {path.name}"
            )
        if mix is not None and path.samefile(mix):
            raise ValueError("The full mix cannot be used as its own group.")
    step = round(rate * 0.4)
    groups = {}
    windows = {}
    for name, path in files.items():
        groups[name], windows[name] = _measure(path, rate, frames, step)
    pairs = []
    lengths = np.minimum(step, frames - np.arange(0, frames, step)) / rate
    for first, second in combinations(groups, 2):
        a, x = windows[first]
        b, y = windows[second]
        together = a & b
        if not together.any():
            continue
        # Power overlap normalized to combined power. Silence and alternating
        # performances cannot contribute. No claim of perceptual masking.
        shared = lengths[together] @ np.minimum(x[together], y[together])
        total = lengths[together] @ (x[together] + y[together])
        if total.sum() <= 0:
            continue
        pairs.append(
            {
                "first": first,
                "second": second,
                "seconds": float(lengths[together].sum()),
                "overlap": float(2 * shared.sum() / total.sum()),
                "strongest_band": BANDS[int(np.argmax(shared))]
                if shared.sum() > 0
                else None,
            }
        )
    return {
        "sample_rate": rate,
        "frames": frames,
        "window_frames": step,
        "band_edges_hz": list(EDGES),
        "groups": groups,
        "pairs": sorted(pairs, key=lambda p: -p["overlap"] * p["seconds"]),
    }
