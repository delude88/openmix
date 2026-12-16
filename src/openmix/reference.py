"""Measure stereo mixes independently, including references at a different rate."""

import math
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy.signal import welch

EDGES = (25, 70, 130, 350, 900, 1800, 4500, 9000, 16000)
BANDS = ("sub", "bass", "low_mid", "body", "mid", "presence", "high", "air")


def profile(path: Path, start: float = 0, seconds: float | None = None) -> dict:
    with sf.SoundFile(path) as stream:
        rate = stream.samplerate
        if stream.channels != 2 or rate < 32000:
            raise ValueError("Reference analysis requires stereo at 32 kHz or higher.")
        if not 0 <= start < stream.frames / rate:
            raise ValueError("Start must be inside the file.")
        offset = round(start * rate)
        available = stream.frames - offset
        if seconds is not None and not 1 <= seconds <= available / rate:
            raise ValueError("Requested range must fit and last at least one second.")
        count = available if seconds is None else round(seconds * rate)
        if count < rate:
            raise ValueError("Need at least one second of audio.")
        stream.seek(offset)
        audio = stream.read(count, dtype="float32")
    if len(audio) != count or not np.isfinite(audio).all():
        raise ValueError("Incomplete or non-finite audio.")
    level = float(pyln.Meter(rate).integrated_loudness(audio))
    if not math.isfinite(level):
        raise ValueError("No measurable loudness in range.")
    # Sum channel powers rather than folding to mono. Bound FFT workspace even
    # for long renders and weight the last partial block by its frame count.
    power = np.zeros(len(BANDS))
    covariance = np.zeros((2, 2))
    peak = 0
    size = 8 * rate
    for i in range(0, count, size):
        block = audio[i : i + size].astype(np.float64)
        covariance += block.T @ block
        peak = max(peak, float(np.max(np.abs(block))))
        freq, psd = welch(
            block, fs=rate, axis=0, nperseg=min(8192, len(block)), nfft=8192
        )
        power += np.histogram(freq, bins=EDGES, weights=psd.sum(axis=1))[0] * len(block)
    if power.sum() <= 0:
        raise ValueError("No measurable energy between 25 Hz and 16 kHz.")
    relative = 10 * np.log10(np.maximum(power / power.sum(), 1e-12))
    left, right = covariance.diagonal()
    cross = covariance[0, 1]
    total = left + right
    rms = 10 * math.log10(total / (2 * count))
    sample_peak = 20 * math.log10(peak)
    return {
        "sample_rate": rate,
        "start_seconds": offset / rate,
        "duration_seconds": count / rate,
        "lufs": level,
        "sample_peak_dbfs": sample_peak,
        "crest_db": sample_peak - rms,
        "correlation": float(cross / math.sqrt(left * right))
        if left and right
        else None,
        "side_fraction": float(np.clip(0.5 - cross / total, 0, 1)),
        "band_share_db": dict(zip(BANDS, relative.tolist())),
    }


def compare(
    mix: Path, reference: Path, start=0, reference_start=0, seconds=None
) -> dict:
    a = profile(mix, start, seconds)
    b = profile(reference, reference_start, seconds)
    return differences(a, b)


def differences(a: dict, b: dict) -> dict:
    delta = {
        key: b[key] - a[key]
        for key in ("lufs", "sample_peak_dbfs", "crest_db", "side_fraction")
    }
    bands = {}
    for key in BANDS:
        x, y = a["band_share_db"][key], b["band_share_db"][key]
        # Avoid chasing numerical noise or missing instruments.
        bands[key] = y - x if min(x, y) >= -60 else None
    valid = [abs(v) for v in bands.values() if v is not None]
    return {
        "band_edges_hz": list(EDGES),
        "mix": a,
        "reference": b,
        "reference_minus_mix": {**delta, "band_share_db": bands},
        "mean_absolute_band_delta_db": sum(valid) / len(valid) if valid else None,
    }
