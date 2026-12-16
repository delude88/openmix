"""Command line entry point."""

import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(prog="openmix")
    commands = parser.add_subparsers(dest="action", required=True)
    live = commands.add_parser("live", help="Read the current Live set via MCP")
    live.add_argument("--expect", type=Path, help="Fail unless this exact set is open")
    pairs = commands.add_parser(
        "pairs", help="Scan aligned mono stems for shared sources"
    )
    pairs.add_argument("files", type=Path, nargs="+")
    pairs.add_argument(
        "--details", action="store_true", help="Include per-second measurements"
    )
    ref = commands.add_parser(
        "reference",
        help="Measure tonal balance, dynamics and stereo against a reference",
    )
    ref.add_argument("mix", type=Path)
    ref.add_argument("reference", type=Path)
    ref.add_argument("--start", type=float, default=0)
    ref.add_argument("--reference-start", type=float, default=0)
    ref.add_argument("--seconds", type=float)
    shape = commands.add_parser(
        "shape", help="Plan group EQ, dynamics and depth for a prepared Live 12 set"
    )
    groups = commands.add_parser(
        "groups",
        help="Measure individual aligned stereo group exports and their overlap",
    )
    groups.add_argument("stems", type=Path)
    shape.add_argument(
        "--stems", type=Path, help="Use aligned stereo exports of all target groups"
    )
    for cmd in (groups, shape):
        cmd.add_argument(
            "--stem-prefix",
            default="",
            help="Exact export prefix including any trailing space",
        )
    shape.add_argument("source", type=Path)
    shape.add_argument(
        "mix", type=Path, help="Stereo render with the processing chain bypassed"
    )
    shape.add_argument("reference", type=Path)
    shape.add_argument(
        "--role",
        action="append",
        default=[],
        metavar="GROUP=ROLE",
        help="Override group detection or skip a group",
    )
    shape.add_argument(
        "--main",
        action="store_true",
        help="Also set a bypassed Compressor at the end of Main",
    )
    shape.add_argument(
        "--out", type=Path, help="Write a new sibling .als (default is preview only)"
    )
    for action, help_text in [
        ("compare", "Compare two files via Ableton Live MCP"),
        ("phase", "Measure lag between aligned mono files"),
        (
            "audition",
            "Make level-matched A/B previews from synchronized stereo renders",
        ),
    ]:
        sub = commands.add_parser(action, help=help_text)
        sub.add_argument("first", type=Path)
        sub.add_argument("second", type=Path)
        if action == "phase":
            sub.add_argument("--start", type=float, default=0)
            sub.add_argument("--seconds", type=float, default=30)
        if action == "audition":
            select = sub.add_mutually_exclusive_group()
            select.add_argument(
                "--start",
                action="append",
                type=float,
                help="Excerpt offset in seconds, repeat for more sections",
            )
            select.add_argument(
                "--auto",
                type=int,
                metavar="N",
                help="Choose N active sections across the song",
            )
            sub.add_argument(
                "--player",
                action="store_true",
                help="Include a standalone offline A/B player",
            )
            sub.add_argument(
                "--reference",
                type=Path,
                help="Also analyze both full renders against this stereo reference",
            )
            sub.add_argument("--out", type=Path, required=True)
            sub.add_argument("--seconds", type=float, required=True)
    args = parser.parse_args()
    try:
        if args.action == "groups":
            from .groups import analyze

            data = analyze(args.stems, args.stem_prefix)
        elif args.action == "reference":
            from .reference import compare

            data = compare(
                args.mix, args.reference, args.start, args.reference_start, args.seconds
            )
        elif args.action == "shape":
            from .live_set import shape

            data = shape(
                args.source,
                args.mix,
                args.reference,
                args.out,
                args.role,
                args.main,
                args.stems,
                args.stem_prefix,
            )
        elif args.action == "pairs":
            from .pairs import scan

            data = scan(args.files, args.details)
        elif args.action == "phase":
            from .phase import analyze

            data = analyze(args.first, args.second, args.start, args.seconds)
        elif args.action == "audition":
            from .audition import audition

            data = audition(
                args.first,
                args.second,
                args.out,
                args.seconds,
                args.start,
                args.auto,
                args.player,
                args.reference,
            )
        else:
            from .bridge import run_query

            data = (
                run_query(expected=args.expect)
                if args.action == "live"
                else run_query(files=(args.first, args.second))
            )
        print(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, RuntimeError, ExceptionGroup) as exc:
        while isinstance(exc, ExceptionGroup):
            exc = exc.exceptions[0]
        parser.error(str(exc) or type(exc).__name__)
