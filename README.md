# OpenMix

OpenMix 0.4 is a local Python CLI for measuring individual group renders, comparing stereo mixes, shaping groups in a prepared Ableton Live 12 set and auditioning the result at equal loudness. It also checks phase relationships between aligned microphones.

The optional [Ableton Live MCP](https://github.com/wstierhout/ableton-live-mcp) bridge remains read-only in OpenMix. The experimental `shape` command works offline on a saved set. It previews changes by default and writes a new sibling set only with `--out`. Live handles rendering. Audio and project files stay local.

[Hear the 0.3 listening examples](https://mannigfalter.de/openmix/0.3/) with a dry mix, the processed mix and a reference.

## Get started

Install [uv](https://docs.astral.sh/uv/), then run these commands from a checkout. Python 3.11 or newer is required. No cloud account, audio interface or API key is needed for the offline commands.

```sh
uv sync --locked
uv run openmix --help
uv run python -m unittest discover -s tests -v
```

## From reference to listening test

### 1. Measure the starting mix

Use a stereo mix and a reference you can access locally. They may have different durations, arrangements and sample rates of at least 32 kHz. Compare whole files or select corresponding passages of at least one second. Times are in seconds. Use a private folder outside the checkout for reports and audio.

```sh
uv run openmix reference ../audio/dry.wav ../audio/target.wav
uv run openmix reference ../audio/dry.wav ../audio/target.wav \
  --start 45 --reference-start 32 --seconds 20
```

Read `reference_minus_mix` as the direction toward the target. A positive presence difference means the reference has a larger fraction of its energy between 1.8 and 4.5 kHz. OpenMix measures the following properties.

* Integrated loudness in LUFS, sample peak in dBFS and crest factor (sample peak minus full-range RMS in dB). Silence affects crest factor. Sample peaks can miss intersample peaks.
* L/R correlation and side energy as a fraction of total mid/side energy. A silent channel makes correlation undefined.
* Relative energy in eight bands from 25 Hz to 16 kHz. Stereo power spectra are summed across channels and normalized within that span. Overall gain cancels. A band more than 60 dB below the sum on either side gets a null difference. The mean absolute difference weights each usable band equally.

Arrangement, instrumentation and mastering affect these values. They measure spectral distance and do not rank sound quality. The analyzer holds one decoded file at a time in memory. Use a section for very long files.

### 2. Shape a prepared Live set

This experimental adapter has been exercised in Live 12.4.17 Standard on macOS. Use trusted, backed-up sets. Live's internal XML format can vary between versions.

1. In a working copy, put **EQ Eight → Compressor → Reverb** as the last three devices directly on each target group. Use fresh stock devices and bypass each one. The adapter reuses those slots and retains parameters outside the plan. Avoid racks, control mappings, sidechains and existing automation on the slots. For optional bus processing, put a bypassed Compressor last on Main.
2. Save the set. Render Main to a stereo WAV with normalization off and enough headroom. Keep the same start, end, rate and routing for the second bounce.
3. Preview the JSON plan. Review the roles and skipped groups, then specify a new sibling filename to write the copy.

```sh
uv run openmix shape ../audio/band.als ../audio/dry.wav ../audio/target.wav \
  --role 'Solo guitar=lead' --role 'FX=skip' --main
uv run openmix shape ../audio/band.als ../audio/dry.wav ../audio/target.wav \
  --role 'Solo guitar=lead' --role 'FX=skip' --main \
  --out ../audio/shaped.als > ../audio/plan.json
```

Group detection uses words in the group name. The roles are `acoustic`, `clean`, `lead`, `rhythm`, `piano`, `texture`, `vocal`, `drums` and `bass`. Unknown or ambiguous names are skipped. Repeat `--role 'Exact group name=role'` for overrides. A recognized group without suitable slots must be prepared or explicitly skipped. Inspect nested groups to avoid processing the same signal twice.

Without `--stems`, the 0.3 algorithm combines role presets with full-mix differences. Limited EQ adjustments (up to ±1.5 dB added to the role curve) follow the low mids, presence and highs. Mix loudness shifts thresholds within ±5 dB and the crest difference adjusts ratios. The role sets pre-delay and decay. The side-energy difference trims the wet percentage within ±18% of its starting value. These heuristics cannot isolate instruments from a stereo render. Identical inputs still get the role presets. No track realignment, automatic mastering or limiter is applied.

The command checks the Live version, target names, device order, bypass state, freeze status and automation references. It preserves relative media paths by writing beside the input and refuses existing destinations. Open the copy in Live, check media and plug-ins, then render the same range as `shaped.wav`. Check peaks and audition in mono and stereo.

### 3. Use individual group measurements (optional, new in 0.4)

From the same bypassed set, export the target groups together as **selected tracks**. Keep the full time range, even where a part drops out. Use stereo post-fader audio at the same sample rate as the dry Main render, without normalization, returns or Main processing. A 32-bit float WAV preserves headroom. Keep group faders static and pans centered for the input-level estimate. Include one file per group, for example `Band Solo guitar.wav` for the group `Solo guitar` with prefix `Band ` including the last space.

```sh
uv run openmix groups ../audio/groups --stem-prefix 'Band ' > ../audio/groups.json
uv run openmix shape ../audio/band.als ../audio/dry.wav ../audio/target.wav \
  --role 'Solo guitar=lead' --role 'FX=skip' --main \
  --stems ../audio/groups --stem-prefix 'Band ' > ../audio/preview.json
```

Review the preview, then repeat the second command with `--out ../audio/measured.als`. The standalone `groups` command reads every matching WAV, AIFF or FLAC. With `shape`, each targeted group needs a full name match after prefix removal, ignoring case and Unicode composition. Missing or ambiguous names, silent groups, invalid samples, different frame counts or rates, and automated group faders stop the workflow. Equal lengths do not guarantee alignment. Confirm the start time and routing in Live.

* **Signal** — Integrated LUFS and sample peaks cover the entire file. Other measurements use active 400 ms windows. The gate is 22 dB below the 95th percentile of windows above −80 dBFS RMS, with a floor of −80 dBFS. Windows shorter than 200 ms are ignored for activity. Each file needs at least one active second.
* **Processing** — The share of energy around each bell or shelf adjusts its gain. The 75th percentile of active RMS, corrected for group fader gain, influences the compressor threshold. Median window crest influences ratio and attack. Wider groups get less reverb. The plan applies fixed settings across the song. Check gain reduction in Live because EQ precedes the compressor.
* **Overlap** — For each simultaneously active pair, OpenMix sums twice the smaller power in each time window and band, then divides by the combined power, weighting by window duration. The score approaches one for equal power distributions. Pairs are ranked by score times shared duration. Use the strongest shared band as a listening cue. Coincident energy alone cannot establish audible masking, so the pair report never triggers cuts.

### 4. Compare synchronized renders

```sh
uv run openmix audition ../audio/dry.wav ../audio/shaped.wav --seconds 9 \
  --auto 4 --reference ../audio/target.wav --player --out ../listening-test
```

Choose `--auto N` to divide the common duration into N regions and select a strong shared excerpt in each. The selector ranks complete non-overlapping windows by the quieter of the two RMS levels. Alternatively use `--start 15 --start 48 --start 92` for specific moments. The default is one excerpt from zero. A and B require aligned stereo renders with the same sample rate. The reference can be a different song.

* Open `index.html` in a Web Audio browser for synchronized playback with a short crossfade. Use Space to play or pause, A and B to switch, and source times to jump. With `--reference`, expand the table for distances across both full renders. The HTML embeds both excerpts and works offline. Treat the file as private audio.
* `A.wav` and `B.wav` contain matching excerpts in order. `AB.wav` alternates A then B for each pair with one second of silence between clips. `sections.json` includes offsets, gains expressed through input and target levels, and optional full-render measurements.
* Each pair gets independent LUFS matching, 10 ms fades and at least 2 dB sample headroom. OpenMix only attenuates and checks the matched levels before 24-bit encoding. No alignment, resampling, boosting or limiting. Select 1–32 excerpts of 1–120 seconds. The embedded player accepts up to 120 seconds per side. Use a new directory each time.

## Phase diagnostics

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
