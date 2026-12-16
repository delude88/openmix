# OpenMix

Local tools for checking a mix in Ableton Live and auditioning changes at equal loudness. OpenMix 0.2 is a Python command-line client. It can inspect the open set, measure timing differences between two microphones, compare audio files and build a stereo A/B reel.

The Live integration uses [Ableton Live MCP](https://github.com/wstierhout/ableton-live-mcp) as a separate process. OpenMix itself only issues read requests. This release leaves mixing decisions and changes to the engineer. It does not record, edit or save Live sets.

## Get started

Install [uv](https://docs.astral.sh/uv/), then run these commands from a checkout. Python 3.11 or newer is required. No cloud account, audio interface or API key is needed for the offline commands.

```sh
uv sync --locked
uv run openmix --help
uv run python -m unittest discover -s tests -v
```

### Compare two synchronized renders

Bounce the same range twice with the same sample rate and time origin. Use a new output directory outside your checkout.

```sh
uv run openmix audition before.wav after.wav --seconds 12 --out ../listening-test
```

Listen to `AB.wav` for twelve seconds of A, a second of silence, then twelve seconds of B. The separate `A.wav` and `B.wav` files also line up for instant switching. Both are stereo 24-bit PCM. The command applies 10 ms fades and uses integrated loudness to attenuate the louder excerpt, reserving 2 dB of sample peak headroom. It never boosts, limits, resamples or aligns the files. Sample headroom does not guarantee a true peak ceiling. Excerpts can be 1–120 seconds long.

### Find related tracks across a song

Export mono stems with **the same start, length and sample rate**. Preserve silence between clips. Use separate files for each microphone. Run the scan outside your public project data.

```sh
uv run openmix pairs ../stems/*.wav --details > ../pair-report.json
```

OpenMix compares each pair for every complete second in which both signals are active. It skips windows more than 18 dB below each track's strongest second or at or below −100 dBFS RMS. The lag search covers ±10 ms. For windows with a full-band absolute correlation peak of at least 0.55 it also checks 45–160 Hz and 250–1800 Hz. Band statistics therefore cover a subset of the full-band windows.

Look up each zero-based `first` and `second` index in `files`. A positive lag means the second file arrives later. With `--details`, measurements include the starting second and triples of lag in samples, correlation at zero lag and signed correlation at the strongest absolute peak. The summary distinguishes the following cases.

| Assessment | Interpretation |
| --- | --- |
| no_overlap | No usable windows in this band |
| short_overlap | Fewer than three usable seconds |
| weak_match | Median absolute peak below 0.65 |
| variable | Mixed peak signs or a broad distribution of lags |
| check_polarity | Stable lag with at least 90% negative peaks |
| consistent | Stable lag with at least 90% positive peaks |

These are screening heuristics. A consistent full-band match can still have different offsets in the lows and mids. Repeated notes can yield several peaks, and coincident passages on independent takes can resemble a shared source. Verify the recording setup, inspect individual sections and audition any change in mono. The command leaves the files untouched.

### Check two microphones

Use mono recordings of the same performance with a common start time and sample rate. The second file is measured relative to the first.

```sh
uv run openmix phase reference.wav second.wav --start 10 --seconds 20
```

Positive lag means the second signal arrives later. For example, a median of 24 samples at 48 kHz is 0.5 ms. The report shows the 10th, 50th and 90th percentiles in samples, zero-lag correlation, absolute peak correlation and the number of positive peaks. Compare the full-band result with 45–160 Hz and 250–1800 Hz.

The search covers ±10 ms in complete two-second windows. Windows more than 16 dB below either signal's strongest window in the band are excluded. The tool analyzes up to 120 seconds of common audio. Different delays across bands, periodic signals, weak correlations or changing polarity make a single offset ambiguous. Audition changes in mono and stereo before applying them. Independent double takes and intentional room delays are poor candidates for automatic alignment.

## Connect Live

Tested with Live 12 Standard on macOS and Ableton Live MCP 2.0.1. Install the upstream server and its Remote Script following the [upstream instructions](https://github.com/wstierhout/ableton-live-mcp/tree/v2.0.1). The executable must be on your PATH.

```sh
uv tool install mcp-server-ableton-live==2.0.1
mcp-server-ableton-live install
```

Save your work, restart Live, and select **AbletonMCP** in a free Control Surface row under **Settings → Tempo & MIDI**. Leave Input and Output set to None.

```sh
mcp-server-ableton-live doctor
uv run openmix live --expect "/path/to/your/working-copy.als"
uv run openmix compare before.wav after.wav
```

The optional `--expect` guard rejects a different or unsaved set. The session summary includes track names, zero-based indices, mute and arm state, tempo and locators. A session snapshot cannot tell you what the mix sounds like. Use `compare` for decoded audio measurements including LUFS, true peak, spectral balance and stereo correlation.

A separate MCP host can use the upstream server directly. Its full toolset includes write access to the open set. Work on a copy and verify its path before making changes. With upstream 2.0.1 a long count-in can cause a recording timeout. AIFF recording can leave an uncropped take and a temporary track. Verify the take, mute the temporary track before a second pass and restore any settings you changed.

## Contributing

Run the tests above before sending changes. Use generated signals in tests. Keep DAW projects, recordings and command output outside Git. Reports can include absolute paths, track names and other project metadata. If you connect a hosted assistant, check which tool outputs it receives.

OpenMix is released under the [MIT license](LICENSE). Third-party software retains its own licenses.
