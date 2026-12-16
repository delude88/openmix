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
            sub.add_argument("--out", type=Path, required=True)
            sub.add_argument("--seconds", type=float, required=True)
    args = parser.parse_args()
    try:
        if args.action == "pairs":
            from .pairs import scan

            data = scan(args.files, args.details)
        elif args.action == "phase":
            from .phase import analyze

            data = analyze(args.first, args.second, args.start, args.seconds)
        elif args.action == "audition":
            from .audition import audition

            data = audition(args.first, args.second, args.out, args.seconds)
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
