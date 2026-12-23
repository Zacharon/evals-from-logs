"""Run everything on the SYNTHETIC set and the sibling set, and write the reports.

Usage: python demo.py
Exits non-zero if a negative control fails.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

from evals_from_logs.evaluation import MOCK_MODELS, evaluate_synthetic, run_models, summarize_other_logs  # noqa: E402
from evals_from_logs.logs import load_logs  # noqa: E402
from evals_from_logs.pii import find_pii  # noqa: E402
from evals_from_logs.pipeline import dump_json, mine, write_artifacts  # noqa: E402
from evals_from_logs.reporting import (  # noqa: E402
    NUMBERS_END,
    NUMBERS_START,
    numbers_block,
    render_report,
    render_sibling,
)
from evals_from_logs.scoring import load_intent_map, load_truth  # noqa: E402
from evals_from_logs.suite import load_suite  # noqa: E402
from scripts.generate_synthetic import DEFAULT_SEED, _write_jsonl, generate  # noqa: E402

SIBLING_FILES = [
    Path("data/sibling_logs/ask-your-docs.queries.jsonl"),
    Path("data/sibling_logs/sql-guardrail.queries.jsonl"),
]


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def update_numbers(summary: dict) -> None:
    page = Path("docs/SYNTHETIC_RESULTS.md")
    if not page.exists():
        return
    text = page.read_text(encoding="utf-8")
    if NUMBERS_START not in text or NUMBERS_END not in text:
        raise SystemExit("docs/SYNTHETIC_RESULTS.md lost its numbers markers")
    head, rest = text.split(NUMBERS_START, 1)
    _, tail = rest.split(NUMBERS_END, 1)
    write_text(page, f"{head}{NUMBERS_START}\n{numbers_block(summary)}\n{NUMBERS_END}{tail}")


def synthetic() -> dict:
    logs, truth_rows = generate(DEFAULT_SEED)
    _write_jsonl(Path("data/synthetic_logs.jsonl"), logs)
    _write_jsonl(Path("data/ground_truth/synthetic_truth.jsonl"), truth_rows)
    records, _ = load_logs([Path("data/synthetic_logs.jsonl")])
    artifacts = mine(records, name="synthetic_logs")
    write_artifacts(artifacts, Path("reports/synthetic"))
    mined_runs = run_models(artifacts["suite"])
    baseline = load_suite("baseline/handwritten_suite.json")
    baseline_runs = run_models(baseline)
    for name in MOCK_MODELS:
        dump_json(Path(f"reports/synthetic/07_run_{name}.json"), mined_runs[name])
        dump_json(Path(f"reports/baseline/run_{name}.json"), baseline_runs[name])
    truth = load_truth("data/ground_truth/synthetic_truth.jsonl")
    hand_map = load_intent_map("data/ground_truth/handwritten_intent_map.json")
    return evaluate_synthetic(records, truth, artifacts, baseline, mined_runs, baseline_runs, hand_map, generate)


def sibling() -> dict:
    records, _ = load_logs(SIBLING_FILES)
    scan: dict[str, int] = {}
    for record in records:
        for text in (record.prompt, record.response):
            for kind, count in find_pii(text).items():
                scan[kind] = scan.get(kind, 0) + count
    artifacts = mine(records, name="sibling_logs")
    write_artifacts(artifacts, Path("reports/sibling"))
    runs = run_models(artifacts["suite"])
    return summarize_other_logs(artifacts, runs, scan)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    summary = {"synthetic": synthetic(), "sibling": sibling()}
    dump_json(Path("reports/summary.json"), summary)
    write_text(Path("reports/synthetic_report.md"), render_report(summary))
    write_text(Path("reports/sibling_report.md"), render_sibling(summary))
    update_numbers(summary)

    print(numbers_block(summary))
    print("\nWrote reports/summary.json, reports/synthetic_report.md, reports/sibling_report.md")
    controls = summary["synthetic"]["negative_controls"]
    failed = [name for name, control in controls.items() if not control["passed"]]
    if failed:
        print(f"NEGATIVE CONTROL FAILED: {json.dumps(failed)}", file=sys.stderr)
        return 1
    print("Negative controls passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
