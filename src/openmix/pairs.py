"""Find correlated pairs in aligned mono stems using bounded memory."""

from contextlib import ExitStack
from itertools import combinations
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal


def _window(x, y, radius):
    x, y = x - x.mean(), y - y.mean()
    scale = np.sqrt(np.sum(x * x) * np.sum(y * y))
    if scale < 1e-12:
        return None
    center = len(x) - 1
    r = (
        signal.correlate(y, x, method="fft")[center - radius : center + radius + 1]
        / scale
    )
    k = np.argmax(abs(r))
    return [int(k - radius), round(float(r[radius]), 5), round(float(r[k]), 5)]


def summarize(rows, rate):
    if not rows:
        return {"windows": 0, "assessment": "no_overlap"}
    lag, zero, peak = np.asarray(rows).T
    q = np.percentile(lag, [10, 50, 90])
    strength = np.median(abs(peak))
    positive = np.mean(peak > 0)
    if len(rows) < 3:
        assessment = "short_overlap"
    elif strength < 0.65:
        assessment = "weak_match"
    elif 0.1 < positive < 0.9 or q[2] - q[0] > max(2, rate * 0.0001):
        assessment = "variable"
    elif positive <= 0.1:
        assessment = "check_polarity"
    else:
        assessment = "consistent"
    return {
        "windows": len(rows),
        "assessment": assessment,
        "lag_samples_p10_median_p90": q.round(2).tolist(),
        "median_ms": round(float(q[1]) / rate * 1000, 4),
        "median_zero_r": round(float(np.median(zero)), 4),
        "median_peak_abs_r": round(float(strength), 4),
        "negative_windows": int(np.sum(peak < 0)),
    }


def scan(paths: list[Path], details: bool = False):
    """Scan 1 s windows. Only matched pairs get the two extra band checks."""
    if len(paths) < 2 or len({p.resolve() for p in paths}) != len(paths):
        raise ValueError("Supply at least two distinct mono stems.")
    with ExitStack() as stack:
        streams = [stack.enter_context(sf.SoundFile(p)) for p in paths]
        rate, frames = streams[0].samplerate, streams[0].frames
        if (
            rate < 8000
            or frames < rate
            or any(
                (f.samplerate, f.frames, f.channels) != (rate, frames, 1)
                for f in streams
            )
        ):
            raise ValueError(
                "Use aligned mono stems of equal length and rate (at least 8 kHz, 1 second)."
            )

        def blocks():
            for f in streams:
                f.seek(0)
            for _ in range(frames // rate):
                yield [f.read(rate, dtype="float64") for f in streams]

        energy = np.array([[np.mean(x * x) for x in block] for block in blocks()])
        if not np.all(np.isfinite(energy)):
            raise ValueError("Non-finite samples.")
        active = energy > np.maximum(energy.max(axis=0) * 10 ** (-18 / 10), 1e-10)
        pairs = {key: [] for key in combinations(range(len(paths)), 2)}
        filters = {
            name: signal.butter(4, band, "bandpass", fs=rate, output="sos")
            for name, band in [("low", (45, 160)), ("mid", (250, 1800))]
        }
        for sec, block in enumerate(blocks()):
            filtered = {}
            for i, j in combinations(np.flatnonzero(active[sec]).tolist(), 2):
                full = _window(block[i], block[j], round(rate * 0.010))
                if not full:
                    continue
                row = {"second": sec, "full": full}
                if abs(full[2]) >= 0.55:
                    for name, sos in filters.items():
                        for idx in (i, j):
                            if (idx, name) not in filtered:
                                filtered[idx, name] = signal.sosfilt(sos, block[idx])
                        row[name] = _window(
                            filtered[i, name], filtered[j, name], round(rate * 0.010)
                        )
                pairs[i, j].append(row)

    output = []
    for (i, j), rows in pairs.items():
        result = {"first": i, "second": j}
        for band in ("full", "low", "mid"):
            result[band] = summarize([row[band] for row in rows if row.get(band)], rate)
        if details:
            result["measurements"] = rows
        output.append(result)
    return {
        "files": [p.name for p in paths],
        "rate": rate,
        "seconds_scanned": frames // rate,
        "window_columns": ["lag_samples", "zero_r", "signed_peak_r"],
        "pairs": output,
    }
