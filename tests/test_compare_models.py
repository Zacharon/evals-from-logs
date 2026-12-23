"""The published model table must come from stored replies that this suite and grader reproduce."""

import json
from pathlib import Path

import pytest

from evals_from_logs.errors import InputError
from evals_from_logs.models import Reply
from evals_from_logs.suite import load_suite, run_suite
from scripts import compare_models, gate_power
from scripts.build_public_demo import models_block

ROOT = Path(__file__).resolve().parent.parent
TESTS = 20


class Knows:
    """Answers the first `right` questions with the required word."""

    def __init__(self, right):
        self.name = f"knows-{right}"
        self.right = right

    def settings(self):
        return {"right": self.right}

    def ask(self, prompt):
        good = int(prompt.split()[-1]) < self.right
        return Reply("tea" if good else "no idea", latency_ms=1500.0, prompt_tokens=5, output_tokens=2, stopped="stop")


@pytest.fixture
def folder(tmp_path):
    """Every compared run, with qwen3 and the short prompt answering fewer tests."""
    suite = {"schema_version": 1, "suite": "s", "tests": [
        {"id": f"t{i}", "prompt": f"question {i}", "rubric": {"required_behaviour": "answer", "must_mention": {"terms": ["tea"], "min_match": 1}}}
        for i in range(TESTS)
    ]}
    (tmp_path / "suite.json").write_text(json.dumps(suite), encoding="utf-8")
    right = {"gemma2-2b": 18, "gemma2-2b-short": 16}
    for name in {name for row in compare_models.COMPARISONS for name in row[1:]}:
        save(tmp_path, name, run_suite(suite, Knows(right.get(name, 8))))
    return tmp_path


def save(folder, name, run):
    (folder / f"{name}.json").write_text(json.dumps(run), encoding="utf-8")


def change(folder, name, edit):
    run = json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
    edit(run)
    save(folder, name, run)


def test_each_row_says_what_the_gate_decided(folder):
    swap, short, same, warm = compare_models.compare_models(folder, folder / "suite.json")
    assert (swap["verdict"], swap["ok"], len(swap["newly_failing"])) == ("worse", False, 10)
    assert (short["verdict"], short["ok"]) == ("can't tell", True)
    assert same["ok"] and warm["ok"] and same["newly_failing"] == []
    first = compare_models.table([swap]).splitlines()[-1]
    assert "90.0% to 40.0% | 10 / 0 | p = 0.002 | **Worse on these tests**, blocked | 1.5 s to 1.5 s" in first


def edit_verdict(run):
    """A forgery that agrees with itself: verdict, checks and totals all changed. Only grading
    the stored reply again can catch it."""
    row = run["results"][0]
    row["passed"] = not row["passed"]
    for check in row["checks"]:
        check["passed"] = row["passed"]
    run["passed"] += 1 if row["passed"] else -1
    run["pass_rate"] = round(run["passed"] / run["tests"], 4)


def other_suite(run):
    run["suite_fingerprint"] = "0" * 64


def old_grader(run):
    run["grading_version"] -= 1


@pytest.mark.parametrize("edit,message", [
    (other_suite, "different suite"), (old_grader, "graded by version"), (edit_verdict, "other verdicts for t0"),
])
def test_a_stored_run_that_does_not_reproduce_is_refused(folder, edit, message):
    change(folder, "qwen3-0.6b", edit)
    with pytest.raises(InputError, match=message):
        compare_models.compare_models(folder, folder / "suite.json")


def test_a_sampled_run_is_checked_against_the_sample_it_names(folder):
    suite = load_suite(folder / "suite.json")
    save(folder, "sampled", run_suite(suite, Knows(8), sample=12))
    run = compare_models.load_model_run(folder / "sampled.json", suite)
    assert run["tests"] == 12
    change(folder, "sampled", lambda r: r["sample"].update(seed=1))
    with pytest.raises(InputError, match="different suite"):
        compare_models.load_model_run(folder / "sampled.json", suite)


def test_published_model_table_is_what_the_committed_replies_score(monkeypatch):
    monkeypatch.chdir(ROOT)
    comparisons = compare_models.compare_models()
    block = models_block(comparisons)
    for page in ("README.md", "docs/MODEL_COMPARISON.md"):
        assert block in (ROOT / page).read_text(encoding="utf-8")
    summary = json.loads((ROOT / "reports/public/summary.json").read_text(encoding="utf-8"))
    assert [(row["verdict"], row["ok"]) for row in summary["model_comparisons"]] == [(row["verdict"], row["ok"]) for row in comparisons]


def test_the_power_tables_in_the_gate_page_are_current():
    assert gate_power.report() in (ROOT / "docs" / "GATE.md").read_text(encoding="utf-8")
    # Six of six changed tests breaking is the smallest regression that blocks: 0.5 ** 6 with every test changing.
    assert gate_power.chance_blocked(6, 0.5, 0.0) == pytest.approx(0.5 ** 6)
