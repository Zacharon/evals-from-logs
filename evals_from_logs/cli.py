"""Command line. Each command builds a dictionary, then prints it as text or JSON."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .errors import EvalsError, InputError
from .llm_drafter import make_llm_drafter
from .logs import load_logs
from .models import LLMModel, get_model
from .pipeline import dump_json, mine, write_artifacts
from .reporting import render_mine, render_report, render_run
from .suite import load_suite, run_suite


def cmd_mine(args: argparse.Namespace) -> dict:
    records, load_stats = load_logs(args.input, skip_invalid=args.skip_invalid)
    name = args.name or Path(args.input[0]).stem
    drafter = make_llm_drafter(LLMModel()) if args.drafter == "llm" else None
    artifacts = mine(records, name=name, drafter=drafter)
    out_dir = Path(args.out) if args.out else Path("runs") / name
    paths = write_artifacts(artifacts, out_dir)
    tests = artifacts["suite"]["tests"]
    thin = sum(1 for t in tests if not t["rubric"]["must_mention"]["terms"] and t["rubric"]["required_behaviour"] != "refuse")
    return {
        "inputs": [Path(p).name for p in args.input],
        "suite_path": paths["suite"],
        "artifacts": paths,
        "skipped_lines": load_stats["skipped"],
        "stats": {
            "records": load_stats["records"],
            "skipped": len(load_stats["skipped"]),
            "groups": artifacts["dedupe"]["stats"]["groups"],
            "exact_duplicates": artifacts["dedupe"]["stats"]["exact_duplicates"],
            "near_duplicates": artifacts["dedupe"]["stats"]["near_duplicates"],
            "clusters": artifacts["cluster"]["stats"]["clusters"],
            "singletons": artifacts["cluster"]["stats"]["singletons"],
            "tests": len(tests),
            "tests_without_content_terms": thin,
            "responses_excluded": artifacts["rubrics"]["stats"]["responses_excluded"],
        },
    }


def cmd_run(args: argparse.Namespace) -> dict:
    suite = load_suite(args.suite)
    result = run_suite(suite, get_model(args.model))
    if args.out:
        dump_json(Path(args.out), result)
    if result["errors"] == result["tests"]:
        first = result["results"][0]["error"]
        raise EvalsError(f"every test failed with a model error. First error: {first}")
    return result


def cmd_report(args: argparse.Namespace) -> dict:
    path = Path(args.dir) / "summary.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise InputError(f"no report found at {path}. Run 'python demo.py' first.") from None
    except json.JSONDecodeError as exc:
        raise InputError(f"{path} is not valid JSON: {exc}") from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="evals_from_logs",
        description="Mine a draft eval suite from prompt/response logs, and run it on a model.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    p_mine = commands.add_parser("mine", help="dedupe, scrub, cluster, sample, draft rubrics, write a suite")
    p_mine.add_argument("--input", required=True, nargs="+", metavar="FILE", help="one or more JSONL log files")
    p_mine.add_argument("--out", help="output folder (default: runs/<input name>, git-ignored)")
    p_mine.add_argument("--name", help="suite name (default: first input's file name)")
    p_mine.add_argument("--drafter", choices=["deterministic", "llm"], default="deterministic",
                        help="rubric drafter (llm needs LLM_BASE_URL and LLM_MODEL)")
    p_mine.add_argument("--skip-invalid", action="store_true", help="skip bad lines instead of stopping")
    p_mine.add_argument("--json", action="store_true", help="print JSON")

    p_run = commands.add_parser("run", help="run a suite on a model and grade it")
    p_run.add_argument("--suite", required=True, metavar="FILE")
    p_run.add_argument("--model", required=True, choices=["mock-good", "mock-bad", "mock-echo", "llm"])
    p_run.add_argument("--out", help="also write the full result to this JSON file")
    p_run.add_argument("--json", action="store_true", help="print JSON")

    p_report = commands.add_parser("report", help="show the committed evaluation report")
    p_report.add_argument("--dir", default="reports", help="folder holding summary.json (default: reports)")
    p_report.add_argument("--json", action="store_true", help="print JSON")
    p_review = commands.add_parser("review", help="record a local reviewer decision; reviewer label is not authenticated")
    for flag in ("suite", "id", "decision", "expected", "reviewer", "note"):
        p_review.add_argument("--"+flag, required=True, choices=["accept","edit","reject"] if flag=="decision" else None)
    p_review.add_argument("--rubric")
    p_review.add_argument("--json", action="store_true")
    p_gate=commands.add_parser("gate", help="fail when pass rate falls below a stored run")
    p_gate.add_argument("--baseline", required=True)
    p_gate.add_argument("--current", required=True)
    p_gate.add_argument("--json", action="store_true")
    return parser


from .gate import gate
from .review import review

COMMANDS = {
    "gate": (gate, lambda r: json.dumps(r)),
    "review": (review, lambda r: json.dumps(r)),
    "mine": (cmd_mine, render_mine),
    "run": (cmd_run, render_run),
    "report": (cmd_report, render_report),
}


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    handler, render = COMMANDS[args.command]
    try:
        result = handler(args)
    except EvalsError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}))
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=1) if args.json else render(result))
    return 1 if result.get("ok") is False else 0
