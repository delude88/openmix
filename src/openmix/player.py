"""Build a self-contained, sample-synchronous Web Audio listening test."""

import base64
import json
from pathlib import Path

import numpy as np
import soundfile as sf


def build(folder: Path, report: dict):
    # Interleaved float32 avoids codec delay and differing browser WAV decoders.
    sources = []
    for stem in ("A", "B"):
        samples, _ = sf.read(folder / f"{stem}.wav", dtype="float32")
        sources.append(
            base64.b64encode(samples.astype("<f4").tobytes()).decode("ascii")
        )
    peaks = [float(np.max(np.abs(x))) for x in np.array_split(samples, 480)]
    template = Path(__file__).with_name("player.html").read_text(encoding="utf-8")
    page = (
        template.replace("__REPORT__", json.dumps(report, allow_nan=False))
        .replace("__PEAKS__", json.dumps(peaks))
        .replace("__SOURCES__", json.dumps(sources))
    )
    (folder / "index.html").write_text(page, encoding="utf-8")
