"""Rebuild demo reports. Use --synthetic-out DIR for an isolated SYNTHETIC run.

Usage: python demo.py
Exits non-zero if a negative control fails.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from evals_from_logs.evaluation import MOCK_MODELS, evaluate_synthetic, run_models, summarize_other_logs
from evals_from_logs.logs import load_logs
from evals_from_logs.pii import find_pii
from evals_from_logs.pipeline import dump_json, mine, refuse_reviewed_suite, write_artifacts
from evals_from_logs.reporting import (
    README_END,
    README_START,
    readme_block,
    render_report,
    render_sibling,
)
from evals_from_logs.scoring import load_intent_map, load_truth
from evals_from_logs.suite import load_suite
from scripts.generate_synthetic import DEFAULT_SEED, _write_jsonl, generate

ROOT = Path(__file__).resolve().parent
SIBLING_FILES = [
    ROOT / "data/sibling_logs/ask-your-docs.queries.jsonl",
    ROOT / "data/sibling_logs/sql-guardrail.queries.jsonl",
]


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def update_readme(summary: dict) -> None:
    readme = ROOT / "README.md"
    if not readme.exists():
        return
    text = readme.read_text(encoding="utf-8")
    if README_START not in text or README_END not in text:
        raise SystemExit("README.md lost its numbers markers")
    head, rest = text.split(README_START, 1)
    _, tail = rest.split(README_END, 1)
    write_text(readme, f"{head}{README_START}\n{readme_block(summary)}\n{README_END}{tail}")


def synthetic(output: Path = ROOT) -> dict:
    input_path = output / "data/synthetic_logs.jsonl"
    truth_path = output / "data/ground_truth/synthetic_truth.jsonl"
    reports = output / "reports"
    stage_dir = reports / "synthetic"
    refuse_reviewed_suite(stage_dir)
    logs, truth_rows = generate(DEFAULT_SEED)
    _write_jsonl(input_path, logs)
    _write_jsonl(truth_path, truth_rows)
    records, _ = load_logs([input_path])
    artifacts = mine(records, name="synthetic_logs")
    write_artifacts(artifacts, stage_dir)
    mined_runs = run_models(artifacts["suite"])
    baseline = load_suite(ROOT / "baseline/handwritten_suite.json")
    baseline_runs = run_models(baseline)
    for name in MOCK_MODELS:
        dump_json(stage_dir / f"07_run_{name}.json", mined_runs[name])
        dump_json(reports / "baseline" / f"run_{name}.json", baseline_runs[name])
    truth = load_truth(truth_path)
    hand_map = load_intent_map(ROOT / "data/ground_truth/handwritten_intent_map.json")
    return evaluate_synthetic(records, truth, artifacts, baseline, mined_runs, baseline_runs, hand_map, generate)


def sibling() -> dict:
    records, _ = load_logs(SIBLING_FILES)
    scan: dict[str, int] = {}
    for record in records:
        for text in (record.prompt, record.response):
            for kind, count in find_pii(text).items():
                scan[kind] = scan.get(kind, 0) + count
    artifacts = mine(records, name="sibling_logs")
    write_artifacts(artifacts, ROOT / "reports/sibling")
    runs = run_models(artifacts["suite"])
    return summarize_other_logs(artifacts, runs, scan)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--synthetic-out", type=Path, metavar="DIR",
                        help="write generated data and synthetic reports under DIR")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    output = args.synthetic_out if args.synthetic_out is not None else ROOT
    reports = output / "reports"
    summary = {"synthetic": synthetic(output)}
    if args.synthetic_out is None:
        summary["sibling"] = sibling()
    dump_json(reports / "summary.json", summary)
    write_text(reports / "synthetic_report.md", render_report(summary))
    if args.synthetic_out is None:
        write_text(reports / "sibling_report.md", render_sibling(summary))
        update_readme(summary)

    print(readme_block(summary))
    if args.synthetic_out is None:
        print("\nWrote reports/summary.json, reports/synthetic_report.md, reports/sibling_report.md")
    else:
        print(f"\nWrote {reports / 'summary.json'} and {reports / 'synthetic_report.md'}")
    controls = summary["synthetic"]["negative_controls"]
    failed = [name for name, control in controls.items() if not control["passed"]]
    if failed:
        print(f"NEGATIVE CONTROL FAILED: {json.dumps(failed)}", file=sys.stderr)
        return 1
    print("Negative controls passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
