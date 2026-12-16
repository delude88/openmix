"""Create gain-matched previews from two already synchronized renders."""

from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf


def audition(first: Path, second: Path, destination: Path, seconds: float) -> dict:
    if not 1 <= seconds <= 120:
        raise ValueError("Choose between 1 and 120 seconds.")
    files = [sf.info(path) for path in (first, second)]
    rate = files[0].samplerate
    count = round(rate * seconds)
    if any(f.channels != 2 or f.samplerate != rate or f.frames < count for f in files):
        raise ValueError(
            "Need two stereo renders at the same rate covering the excerpt."
        )
    meter = pyln.Meter(rate)
    fade = np.linspace(0, 1, round(0.01 * rate))[:, None]
    clips, levels = [], []
    for path in (first, second):
        clip, _ = sf.read(path, frames=count)
        if not np.all(np.isfinite(clip)):
            raise ValueError("Invalid samples.")
        clip[: len(fade)] *= fade
        clip[-len(fade) :] *= fade[::-1]
        level = meter.integrated_loudness(clip)
        if not np.isfinite(level):
            raise ValueError("Cannot match a silent render.")
        levels.append(float(level))
        clips.append(clip)

    # Attenuate only. Reserve at least 2 dB sample headroom in both outputs.
    target = min(
        level - max(0, 2 + 20 * np.log10(np.max(np.abs(clip))))
        for clip, level in zip(clips, levels)
    )
    for clip, level in zip(clips, levels):
        clip *= 10 ** ((target - level) / 20)
    destination.mkdir(parents=True, exist_ok=False)
    for name, clip in zip(("A", "B"), clips):
        sf.write(destination / f"{name}.wav", clip, rate, subtype="PCM_24")
    pair = np.concatenate((clips[0], np.zeros((rate, 2)), clips[1]))
    sf.write(destination / "AB.wav", pair, rate, subtype="PCM_24")
    return {
        "sample_rate": rate,
        "frames_each": count,
        "input_lufs_after_fades": levels,
        "target_lufs": float(target),
        "b_start_seconds": 1 + count / rate,
    }
