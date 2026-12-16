"""Measure lag between two mono recordings of a common source."""

from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal


def measure(x, y, rate, band=None):
    """Report signed sample lag. Positive means the second signal arrives later."""
    size = 2 * rate
    radius = round(rate * 0.010)
    if band:
        sos = signal.butter(4, band, btype="bandpass", fs=rate, output="sos")
        x, y = signal.sosfilt(sos, x), signal.sosfilt(sos, y)
    rows = []
    for i in range(0, len(x) - size + 1, size):
        a, b = x[i : i + size], y[i : i + size]
        a, b = a - a.mean(), b - b.mean()
        ex, ey = np.mean(a * a), np.mean(b * b)
        if min(ex, ey) < 1e-12:
            continue
        corr = signal.correlate(b, a, method="fft")[size - 1 - radius : size + radius]
        corr /= size * np.sqrt(ex * ey)
        j = np.argmax(abs(corr))
        rows.append((ex, ey, j - radius, corr[radius], corr[j]))
    if not rows:
        return {"status": "insufficient_signal"}
    values = np.asarray(rows)
    active = values[:, :2] >= values[:, :2].max(axis=0) * 10 ** (-16 / 10)
    values = values[active.all(axis=1)]
    if not len(values):
        return {"status": "no_common_active_windows"}
    q = np.percentile(values[:, 2], [10, 50, 90])
    return {
        "windows": len(values),
        "lag_samples_p10_median_p90": q.round(2).tolist(),
        "median_ms": round(float(q[1]) * 1000 / rate, 4),
        "median_zero_lag_r": round(float(np.median(values[:, 3])), 3),
        "median_abs_peak_r": round(float(np.median(abs(values[:, 4]))), 3),
        "positive_peaks": int((values[:, 4] > 0).sum()),
    }


def analyze(reference: Path, other: Path, start: float, seconds: float) -> dict:
    if not (0 <= start < np.inf and 2 <= seconds <= 120):
        raise ValueError("Choose a nonnegative start and 2 to 120 seconds.")
    a, b = sf.info(reference), sf.info(other)
    rate = a.samplerate
    if a.channels != 1 or b.channels != 1 or rate != b.samplerate or rate < 8000:
        raise ValueError(
            "Use two mono recordings at the same sample rate of at least 8 kHz."
        )
    offset = round(start * rate)
    count = min(a.frames - offset, b.frames - offset, round(seconds * rate))
    count -= count % (2 * rate)
    if count < 2 * rate:
        raise ValueError("Need at least two seconds of overlapping audio.")
    x, y = (sf.read(path, start=offset, frames=count)[0] for path in (reference, other))
    if not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):
        raise ValueError("Invalid samples.")
    return {
        "sample_rate": rate,
        "start_frame": offset,
        "frames": count,
        "full": measure(x, y, rate),
        "low_45_160": measure(x, y, rate, (45, 160)),
        "mid_250_1800": measure(x, y, rate, (250, 1800)),
    }
