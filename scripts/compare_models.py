"""Put the stored real-model runs through the gate and print the comparison.

Run python -m scripts.compare_models from the repository root. No model is asked:
the replies are committed in reports/public/models/. Each one is graded again here,
so the table cannot drift from the suite or the grader. How the runs were made is in
docs/MODEL_COMPARISON.md.
"""

from __future__ import annotations

from pathlib import Path

from evals_from_logs.errors import InputError
from evals_from_logs.gate import compare, load_run
from evals_from_logs.reporting import p_text, pct
from evals_from_logs.rubrics import GRADING_VERSION, grade
from evals_from_logs.runs import pick_sample, suite_fingerprint
from evals_from_logs.suite import live_tests, load_suite

RUNS = Path("reports/public/models")
SUITE = Path("reports/public/06_suite.json")
# What changed, baseline run, new run. Chosen in docs/MODEL_COMPARISON_PLAN.md before any model ran.
COMPARISONS = [
    ("Swap gemma2:2b for the smaller qwen3:0.6b", "gemma2-2b", "qwen3-0.6b"),
    ('Tell gemma2:2b to "Answer in one short sentence."', "gemma2-2b", "gemma2-2b-short"),
    ("Nothing: qwen3:0.6b run twice", "qwen3-0.6b", "qwen3-0.6b-repeat"),
    ("Nothing: qwen3:0.6b twice with random sampling on", "qwen3-0.6b-warm-1", "qwen3-0.6b-warm-2"),
]


def load_model_run(path: Path, suite: dict) -> dict:
    """Refuse a stored run that the current suite and grader would not reproduce."""
    run = load_run(path)
    live = live_tests(suite)
    if sample := run.get("sample"):
        live = pick_sample(live, sample["tests"], sample["seed"])
    tests = {test["id"]: test for test in live}
    if run["suite_fingerprint"] != suite_fingerprint(list(tests.values())):
        raise InputError(f"{path}: made with a different suite. Run the model again on the current one.")
    if run["grading_version"] != GRADING_VERSION:
        raise InputError(f"{path}: graded by version {run['grading_version']} of the grader; this is version {GRADING_VERSION}.")
    changed = [row["id"] for row in run["results"] if grade(tests[row["id"]]["rubric"], row["response"])["passed"] != row["passed"]]
    if changed:
        raise InputError(f"{path}: grading the stored replies again gives other verdicts for {', '.join(changed)}")
    return run


def compare_models(folder: Path = RUNS, suite_path: Path = SUITE) -> list[dict]:
    suite = load_suite(suite_path)
    runs = {name: load_model_run(folder / f"{name}.json", suite) for pair in COMPARISONS for name in pair[1:]}
    return [
        {"change": change, "baseline_run": f"{old}.json", "current_run": f"{new}.json", **compare(runs[old], runs[new])}
        for change, old, new in COMPARISONS
    ]


def verdict_cell(result: dict) -> str:
    words = result["verdict"].capitalize()
    if result["verdict"] in ("worse", "better"):
        words += " on these tests"
    return f"**{words}**, " + ("passes" if result["ok"] else "blocked")


def seconds(side: dict) -> str:
    return f"{side['usage']['latency_ms']['p50'] / 1000:.1f} s"


def table(results: list[dict]) -> str:
    lines = [
        "| What changed | Tests passed | Broke / fixed | p-value (exact McNemar) | Gate says | Median time per reply |",
        "|---|---|---|---|---|---|",
    ]
    for result in results:
        old, new = result["baseline"], result["current"]
        lines.append(
            f"| {result['change']} | {pct(old['pass_rate'])} to {pct(new['pass_rate'])} | "
            f"{len(result['newly_failing'])} / {len(result['newly_passing'])} | {p_text(result['p_value'])} | "
            f"{verdict_cell(result)} | {seconds(old)} to {seconds(new)} |"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    print(table(compare_models()))
