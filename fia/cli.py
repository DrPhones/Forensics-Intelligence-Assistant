"""Command line: python -m fia <command>. Exit codes: 0 success, 1 failed check, 2 error."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .analysis import analyze_case
from .case import init_case
from .engines.external import load_tools
from .evidence import add_evidence
from .model import Authorization, FIAError
from .report import build_report
from .synthetic import write_samples
from .verify import verify_case


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fia", description="Forensics Intelligence Assistant")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="create a new case directory")
    init.add_argument("--case-dir", type=Path, required=True)
    init.add_argument("--case-id", required=True)
    init.add_argument("--title", required=True)
    init.add_argument("--examiner", required=True)
    init.add_argument("--auth-ref", required=True, help="warrant, consent or lab authorization ID")
    init.add_argument("--auth-scope", required=True, help="comma-separated: sqlite,plist")
    init.add_argument("--auth-valid-until", required=True, help="YYYY-MM-DD")

    add = commands.add_parser("add", help="acquire an evidence file into the case")
    add.add_argument("--case-dir", type=Path, required=True)
    add.add_argument("--source", type=Path, required=True)

    for name, text in (("analyze", "run the engines on all evidence"),
                       ("report", "write reports/report.json and report.html")):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("--case-dir", type=Path, required=True)
        if name == "analyze":
            sub.add_argument("--tools", type=Path, metavar="FILE",
                             help="JSON file naming the external tools adapters may run "
                                  "(schema fia.tools/1); without it no adapter runs")

    verify = commands.add_parser("verify", help="read-only verification of the whole case")
    verify.add_argument("--case-dir", type=Path, required=True)
    verify.add_argument("--skip-originals", action="store_true",
                        help="do not re-hash the original sources")
    verify.add_argument("--expected-head", metavar="SHA256",
                        help="custody head hash recorded earlier outside the case; fails if it "
                             "is no longer in the log (detects removed events)")

    synthetic = commands.add_parser("synthetic", help="write synthetic sample evidence")
    synthetic.add_argument("--output-dir", type=Path, required=True)
    return parser


def _tolerant_output() -> None:
    """Never fail on printing: a console that cannot show a character (an Arabic file name on
    a legacy Windows code page) gets an escape sequence instead of an exception."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="backslashreplace")


def main(argv: list[str] | None = None) -> int:
    _tolerant_output()
    args = build_parser().parse_args(argv)
    try:
        if args.command == "init":
            auth = Authorization.create(args.auth_ref, args.auth_scope.split(","),
                                        args.auth_valid_until)
            case = init_case(args.case_dir, args.case_id, args.title, args.examiner, auth)
            print(f"Case {case.case_id} created")
        elif args.command == "add":
            entry = add_evidence(args.case_dir, args.source)
            print(f"Acquired {entry['type']} {entry['evidence_id']} sha256={entry['original']['sha256']}")
            for note in entry["notes"]:
                print(f"Note: {note}")
        elif args.command == "analyze":
            tools = load_tools(args.tools) if args.tools else None
            summaries = analyze_case(args.case_dir, tools=tools)
            for item in summaries:
                print(f"{item['evidence_id']} {item['engine_id']}: {item['status']} "
                      f"({item['artifacts']} artifacts, {item['warnings']} warnings)")
            if any(item["status"] == "error" for item in summaries):
                return 1
        elif args.command == "report":
            paths = build_report(args.case_dir)
            print(f"Report written: {paths['json']} and {paths['html']}")
        elif args.command == "verify":
            result = verify_case(args.case_dir, check_originals=not args.skip_originals,
                                 expected_head=args.expected_head)
            print(json.dumps(result, indent=2))
            return 0 if result["verified"] else 1
        elif args.command == "synthetic":
            for kind, path in write_samples(args.output_dir).items():
                print(f"{kind}: {path}")
    except (FIAError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # last-resort boundary: one line, no traceback, exit code 2
        print(f"Error: unexpected {type(error).__name__}: {error}"[:500], file=sys.stderr)
        return 2
    return 0
