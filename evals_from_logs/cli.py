"""Command line. Each command builds a dictionary, then prints it as text or JSON."""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from contextlib import suppress
from pathlib import Path

from .errors import EvalsError, InputError
from .gate import gate
from .llm_drafter import make_llm_drafter
from .logs import load_logs
from .models import MOCKS, LLMModel, get_model
from .pipeline import dump_json, mine, refuse_reviewed_suite, write_artifacts
from .reporting import render_gate, render_mine, render_report, render_review, render_run, render_sessions
from .review import review
from .runs import dump_run, refuse_input_as_output, write_whole
from .sessions import LOG_FILE, REVIEW_FILE, collect_sessions, session_files
from .suite import held_back_stats, load_suite, run_suite


def cmd_sessions(args: argparse.Namespace) -> dict:
    files, subagent_files = session_files(args.input)
    log, review_list = Path(args.out) / LOG_FILE, Path(args.out) / REVIEW_FILE
    for path in (log, review_list):
        refuse_input_as_output("--out", str(path), [str(source) for source in files.values()])
    records, found = collect_sessions(files, subagent_files)
    write_whole(log, "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records))
    dump_json(review_list, found)
    return {"log_path": log.as_posix(), "review_path": review_list.as_posix(), "stats": found["stats"], "unknown_lines": found["unknown_lines"]}


def cmd_mine(args: argparse.Namespace) -> dict:
    records, load_stats = load_logs(args.input, skip_invalid=args.skip_invalid)
    name = args.name or Path(args.input[0]).stem
    out_dir = Path(args.out) if args.out else Path("runs") / name
    refuse_reviewed_suite(out_dir)  # before the slow stages; write_artifacts checks again
    drafter = make_llm_drafter(LLMModel()) if args.drafter == "llm" else None
    artifacts = mine(records, name=name, drafter=drafter, count_off_topic=args.count_off_topic)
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
            **held_back_stats(artifacts["suite"]),
            "responses_excluded": artifacts["rubrics"]["stats"]["responses_excluded"],
        },
    }


def cmd_run(args: argparse.Namespace) -> dict:
    if args.resume and not args.out:
        raise InputError("--resume needs --out: the unfinished replies are kept beside that file")
    refuse_input_as_output("--out", args.out, [args.suite, args.system_file])
    system = args.system
    if args.system_file:
        try:
            system = Path(args.system_file).read_text(encoding="utf-8").strip()
        except (OSError, ValueError) as exc:
            raise InputError(f"cannot read system prompt {args.system_file}: {exc}") from None
    model = get_model(args.model, system=system, max_tokens=args.max_tokens, temperature=args.temperature, seed=args.seed)
    suite = load_suite(args.suite)
    real = hasattr(model, "ask")
    result = run_suite(
        suite, model, out=Path(args.out) if args.out and real else None, resume=args.resume,
        sample=args.sample, sample_seed=args.sample_seed,
        progress=(lambda done, total: print(f"{done} of {total}", file=sys.stderr, flush=True)) if real else None,
    )
    if args.out and not real:  # run_suite has already saved a real model's result
        dump_run(Path(args.out), result)
    if result["errors"] == result["tests"]:
        first = result["results"][0]["error"]
        raise EvalsError(f"every test failed with a model error. First error: {first}")
    # A run with holes in it must not look finished to a script that checks the exit code.
    return {**result, "ok": False} if result["errors"] else result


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
        prog="evals-from-logs",
        description="Turn chat logs or coding-agent sessions into a draft eval suite, run it on a model, and compare two runs.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    p_sessions = commands.add_parser("sessions", help="read Claude Code or Codex session files; write a log for mine and a list of failures to check")
    p_sessions.add_argument("--input", required=True, nargs="+", metavar="PATH", help="session .jsonl files, or folders to search for them")
    p_sessions.add_argument("--out", default="runs/sessions", help="output folder (default: runs/sessions)")
    p_sessions.add_argument("--json", action="store_true", help="print JSON")

    p_mine = commands.add_parser("mine", help="dedupe, scrub, cluster, sample, draft rubrics, write a suite")
    p_mine.add_argument("--input", required=True, nargs="+", metavar="FILE", help="one or more JSONL log files")
    p_mine.add_argument("--out", help="output folder (default: runs/<input name>, git-ignored)")
    p_mine.add_argument("--name", help="suite name (default: first input's file name)")
    p_mine.add_argument("--drafter", choices=["deterministic", "llm"], default="deterministic",
                        help="rubric drafter (llm needs LLM_BASE_URL and LLM_MODEL)")
    p_mine.add_argument("--skip-invalid", action="store_true", help="skip bad lines instead of stopping")
    p_mine.add_argument("--count-off-topic", action="store_true",
                        help="count drafts that accept a fixed off-topic reply; only for rebuilding the published suite, which is older than that check")
    p_mine.add_argument("--json", action="store_true", help="print JSON")

    p_run = commands.add_parser("run", help="run a suite on a model and grade it")
    p_run.add_argument("--suite", required=True, metavar="FILE")
    p_run.add_argument("--model", required=True,
                       help=f"{', '.join(MOCKS)}, llm (any chat-completions server), or ollama:NAME for an installed local model")
    p_run.add_argument("--out", help="also write the full result, with every raw reply, to this JSON file")
    p_run.add_argument("--resume", action="store_true", help="finish an interrupted run: ask only the tests with no reply yet")
    system = p_run.add_mutually_exclusive_group()
    system.add_argument("--system", help="system prompt")
    system.add_argument("--system-file", metavar="FILE", help="file holding the system prompt")
    p_run.add_argument("--max-tokens", type=int, help="output token limit per reply (ollama default: 256)")
    p_run.add_argument("--temperature", type=float, help="sampling temperature (default: 0)")
    p_run.add_argument("--seed", type=int, help="sampling seed sent to the model (ollama default: 0)")
    p_run.add_argument("--sample", type=int, metavar="N", help="run a fixed random subset of N tests")
    p_run.add_argument("--sample-seed", type=int, default=0, help="which random subset (default: 0)")
    p_run.add_argument("--json", action="store_true", help="print JSON")

    p_report = commands.add_parser("report", help="show the committed evaluation report")
    p_report.add_argument("--dir", default="reports", help="folder holding summary.json (default: reports)")
    p_report.add_argument("--json", action="store_true", help="print JSON")

    p_review = commands.add_parser("review", help="record a local reviewer decision; reviewer label is not authenticated")
    p_review.add_argument("--suite", required=True, metavar="FILE", help="suite file to change in place")
    p_review.add_argument("--id", required=True, help="test id in the inspected suite")
    p_review.add_argument("--decision", required=True, choices=["accept", "edit", "reject"])
    p_review.add_argument("--expected", required=True, metavar="SHA256",
                          help="SHA256 of the suite file you inspected, in either letter case")
    p_review.add_argument("--reviewer", required=True, help="local label, not a verified identity")
    p_review.add_argument("--note", required=True, help="reason for the decision")
    p_review.add_argument("--rubric", metavar="FILE", help="full replacement rubric JSON (edit only)")
    p_review.add_argument("--json", action="store_true", help="print JSON")

    p_gate = commands.add_parser("gate", help="compare two stored runs test by test; exit 1 to block, 2 if they cannot be compared")
    p_gate.add_argument("--baseline", required=True, metavar="FILE", help="stored run to compare against (from run --out)")
    p_gate.add_argument("--current", required=True, metavar="FILE", help="stored run of the same suite to check")
    p_gate.add_argument("--must-pass", metavar="FILE", help="test ids, one per line; any one newly failing blocks")
    p_gate.add_argument("--markdown", metavar="FILE", help="also append a Markdown summary, for example to $GITHUB_STEP_SUMMARY")
    p_gate.add_argument("--json", action="store_true", help="print JSON")
    return parser


COMMANDS = {
    "gate": (gate, render_gate),
    "review": (review, render_review),
    "sessions": (cmd_sessions, render_sessions),
    "mine": (cmd_mine, render_mine),
    "run": (cmd_run, render_run),
    "report": (cmd_report, render_report),
}


def _run(args: argparse.Namespace) -> int:
    handler, render = COMMANDS[args.command]
    try:
        result = handler(args)
    except EvalsError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}))
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 2 if args.command == "gate" else 1  # so CI can tell "worse" from "could not compare"
    print(json.dumps(result, indent=1) if args.json else render(result))
    return 1 if result.get("ok") is False else 0


def _report_crash() -> None:
    """Say what went wrong, if anyone can still read it. Text left for a closed pipe is
    thrown away, or Python would try it again on the way out and change the exit code."""
    with suppress(OSError, ValueError):
        traceback.print_exc()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (OSError, ValueError):
            with suppress(OSError, ValueError):
                os.dup2(os.open(os.devnull, os.O_WRONLY), stream.fileno())


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        code = _run(args)
        sys.stdout.flush()  # here, so a verdict that could not be delivered is noticed
        return code
    except Exception:
        if args.command != "gate":
            raise
        _report_crash()  # a crash exits 1 by default, which would read as "worse"
        return 2
