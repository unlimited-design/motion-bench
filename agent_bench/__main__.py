"""Command-line interface for the offline evaluator."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from .core import summarize
from .motion import motion_summary, rubric_template
from .runner import DATASETS, dataset, run_main
from .video import from_comparison


def _check_identity(public_name):
    """Verify both effective Git identities without printing their values."""
    if not public_name.strip() or any(c in public_name for c in "<>\r\n"):
        raise ValueError("provide a public display name")
    emails = set()
    for role in ("AUTHOR", "COMMITTER"):
        try:
            result = subprocess.run(
                ["git", "var", f"GIT_{role}_IDENT"], capture_output=True, timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise ValueError("Git identity unavailable") from None
        ident = result.stdout.decode("utf-8", errors="replace").rstrip("\r\n")
        match = re.fullmatch(
            r"([^<>\r\n]+) <((?:[0-9]+\+)?[a-zA-Z0-9-]+@users\.noreply\.github\.com)> [0-9]+ [+-][0-9]{4}",
            ident,
        )
        if result.returncode or not match or match[1] != public_name:
            raise ValueError(f"check Git {role} public name and GitHub noreply email")
        emails.add(match[2])
    if len(emails) != 1:
        raise ValueError("Git author and committer emails differ")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "run":
        return run_main(argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run", help="compare videos with a visual judge or run the motion40 demo")
    identity = sub.add_parser("check-identity", help="check the next Git commit's public identity")
    identity.add_argument("--public-name", required=True, help="expected public display name")
    export = sub.add_parser("export-dataset", help="write all prompts, checks and available tags offline")
    export.add_argument("--dataset", choices=DATASETS, required=True)
    export.add_argument("-o", "--out", dest="output", type=Path, required=True, help="new JSON file")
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
        if args.command == "check-identity":
            _check_identity(args.public_name)
            print("Git display names and noreply email format verified.")
            return 0
        if args.command == "export-dataset":
            args.output.parent.mkdir(parents=True, exist_ok=True)
            result = {"version": 1, "dataset": args.dataset, "duration_seconds": 6,
                      "cases": dataset(args.dataset)}
        else:
            data = json.loads(args.input.read_text(encoding="utf-8"))
        if args.command == "summarize":
            result = summarize(data)
        elif args.command == "import-video":
            result = from_comparison(data, review_mode=args.review_mode or "fixed")
        elif args.command.startswith("motion-"):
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
