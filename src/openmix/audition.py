"""Create gain-matched previews from synchronized stereo renders."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pyloudnorm as pyln
import soundfile as sf


def _auto(paths, frames, count, number):
    """Select the loudest common non-overlapping excerpt in each time slice."""
    windows = frames // count
    if not 1 <= number <= min(32, windows):
        raise ValueError("Choose 1–32 sections that fit the common duration.")
    scores = np.full(windows, np.inf)
    for path in paths:
        with sf.SoundFile(path) as audio:
            for i in range(windows):
                block = audio.read(count, dtype="float32")
                if not np.isfinite(block).all():
                    raise ValueError("Invalid samples.")
                scores[i] = min(scores[i], np.mean(block.astype(float) ** 2))
    return [
        int(part[np.argmax(scores[part])]) * count
        for part in np.array_split(np.arange(windows), number)
    ]


def _match(paths, rate, start, count):
    meter = pyln.Meter(rate)
    fade = np.linspace(0, 1, round(0.01 * rate))[:, None]
    clips, levels = [], []
    for path in paths:
        clip, _ = sf.read(path, start=start, frames=count)
        if len(clip) != count or not np.isfinite(clip).all():
            raise ValueError("Incomplete or invalid samples.")
        clip[: len(fade)] *= fade
        clip[-len(fade) :] *= fade[::-1]
        level = meter.integrated_loudness(clip)
        if not np.isfinite(level):
            raise ValueError(f"Cannot match silence at {start / rate:g} s.")
        levels.append(float(level))
        clips.append(clip)
    target = float(
        min(
            level - max(0, 2 + 20 * np.log10(np.max(np.abs(clip))))
            for clip, level in zip(clips, levels)
        )
    )
    for clip, level in zip(clips, levels):
        clip *= 10 ** ((target - level) / 20)
    measured = [float(meter.integrated_loudness(c)) for c in clips]
    if not all(np.isfinite(v) and abs(v - target) < 0.1 for v in measured):
        raise ValueError(
            "Loudness gating changed after attenuation. Choose a louder excerpt."
        )
    return clips, {
        "start_seconds": start / rate,
        "input_lufs_after_fades": levels,
        "target_lufs": target,
        "output_lufs": measured,
    }


def audition(
    first: Path,
    second: Path,
    destination: Path,
    seconds: float,
    starts=None,
    auto=None,
    player=False,
    reference: Path | None = None,
) -> dict:
    if not 1 <= seconds <= 120:
        raise ValueError("Choose between 1 and 120 seconds.")
    paths = (first, second)
    files = [sf.info(path) for path in paths]
    rate = files[0].samplerate
    count = round(rate * seconds)
    frames = min(f.frames for f in files)
    if rate < 8000 or any(f.channels != 2 or f.samplerate != rate for f in files):
        raise ValueError(
            "Need synchronized stereo renders at the same rate (8 kHz or higher)."
        )
    if destination.exists():
        raise FileExistsError(destination)
    if auto is not None:
        if starts is not None:
            raise ValueError("Choose explicit starts or automatic selection.")
        offsets = _auto(paths, frames, count, auto)
    else:
        starts = [0] if starts is None else starts
        if not 1 <= len(starts) <= 32 or any(
            not 0 <= s <= frames / rate or round(s * rate) + count > frames
            for s in starts
        ):
            raise ValueError("Choose 1–32 complete excerpts inside both files.")
        offsets = [round(s * rate) for s in starts]
    if player and len(offsets) * count > rate * 120:
        raise ValueError("The offline player supports up to 120 seconds per side.")
    if 2 * len(offsets) * (count + rate) * 6 >= 2**32 - 128:
        raise ValueError(
            "Reel exceeds WAV size limit. Choose fewer or shorter excerpts."
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    sections = []
    with TemporaryDirectory(dir=destination.parent) as tmp:
        folder = Path(tmp)

        def output(stem):
            return sf.SoundFile(
                folder / f"{stem}.wav",
                "w",
                samplerate=rate,
                channels=2,
                subtype="PCM_24",
            )

        gap = np.zeros((rate, 2))
        with output("A") as a, output("B") as b, output("AB") as reel:
            for offset in offsets:
                (x, y), spec = _match(paths, rate, offset, count)
                if sections:
                    reel.write(gap)
                spec["a_start_seconds"] = reel.tell() / rate
                a.write(x)
                b.write(y)
                reel.write(x)
                reel.write(gap)
                spec["b_start_seconds"] = reel.tell() / rate
                reel.write(y)
                sections.append(spec)
        report = {"sample_rate": rate, "frames_each": count, "sections": sections}
        if reference is not None:
            from .reference import differences, profile

            target = profile(reference)
            report["full_renders"] = {
                key: differences(profile(path), target)
                for key, path in zip(("A", "B"), paths)
            }
        if len(sections) == 1:
            report.update(sections[0])
        (folder / "sections.json").write_text(
            json.dumps(report, indent=2, allow_nan=False)
        )
        if player:
            from .player import build

            build(folder, report)
        destination.mkdir()
        for file in folder.iterdir():
            file.rename(destination / file.name)
    return report
