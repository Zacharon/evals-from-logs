"""Check that mining reports the scope of the weak-draft count."""

import json
from pathlib import Path

from evals_from_logs.cli import main
from evals_from_logs.reporting import render_mine


def test_thin_draft_count_excludes_refusals_and_says_so(tmp_path, capsys):
    log = Path(__file__).resolve().parent.parent / "data" / "synthetic_logs.jsonl"
    out = tmp_path / "mined"
    assert main(["mine", "--input", str(log), "--out", str(out), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    tests = json.loads((out / "06_suite.json").read_text(encoding="utf-8"))["tests"]
    without_terms = [test for test in tests if not test["rubric"]["must_mention"]["terms"]]
    refusal_count = sum(test["rubric"]["required_behaviour"] == "refuse" for test in without_terms)
    assert refusal_count > 0
    thin_count = len(without_terms) - refusal_count
    assert result["stats"]["tests_without_content_terms"] == thin_count
    assert f"non-refusal tests with no content terms: {thin_count}" in render_mine(result)
