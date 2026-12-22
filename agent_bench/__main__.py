"""Command-line interface for the offline evaluator."""

import argparse
import json
from pathlib import Path

from .core import summarize
from .motion import motion_summary, rubric_template
from .video import from_comparison


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command, help_text in [
        ("summarize", "aggregate a normalized evaluation bundle"),
        ("import-video", "normalize a paired-video comparison JSON export"),
        ("motion-report", "summarize video motion, rubric dimensions and paired checks"),
        ("motion-template", "create an editable rubric with empty dimension tags"),
    ]:
        action = sub.add_parser(command, help=help_text)
        action.add_argument("input", type=Path, help="local JSON file")
        action.add_argument("-o", "--output", type=Path, help="new JSON file (default: stdout)")
        if command.startswith("motion-"):
            action.add_argument("--video", action="store_true", help="input is a paired video comparison export")
        if command in ("import-video", "motion-report"):
            action.add_argument("--review-mode", choices=("blind", "fixed"),
                                help="video review source (default: blind for motion-report; fixed for import-video)")
        if command == "motion-report":
            action.add_argument("--rubric", type=Path, help="local motion tag rubric JSON")
            action.add_argument("--track", action="append", default=[], help="limit to a track (repeatable)")
    args = parser.parse_args(argv)
    if args.command == "motion-report" and args.review_mode is not None and not args.video:
        parser.error("--review-mode on motion-report requires --video")
    try:
        data = json.loads(args.input.read_text(encoding="utf-8"))
        if args.command == "summarize":
            result = summarize(data)
        elif args.command == "import-video":
            result = from_comparison(data, review_mode=args.review_mode or "fixed")
        else:
            if args.video:
                data = from_comparison(data, review_mode=getattr(args, "review_mode", None) or "blind")
            if args.command == "motion-template":
                result = rubric_template(data)
            else:
                rubric = json.loads(args.rubric.read_text(encoding="utf-8")) if args.rubric else None
                result = motion_summary(data, rubric=rubric, tracks=args.track)
        payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if args.output is None:
            print(payload, end="")
        else:
            with args.output.open("x", encoding="utf-8") as dest:
                dest.write(payload)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
