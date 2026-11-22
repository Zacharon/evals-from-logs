"""Evidence pages must refuse stale model runs and escape public text."""

import copy
import json
from pathlib import Path

import pytest

from scripts.build_public_demo import load_model_run, public_numbers, render_examples

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("digest,ids,message", [
    ("old", ["one"], "stale"), ("current", ["other"], "test identities"),
])
def test_page_refuses_model_results_from_other_suite(tmp_path, digest, ids, message):
    path = tmp_path / "model.json"
    path.write_text(json.dumps({"execution": {"suite_sha256": digest}, "results": [{"id": mid} for mid in ids]}), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_model_run(path, {"tests": [{"id": "one"}]}, "current")


def test_page_refuses_a_model_run_with_inference_errors(tmp_path):
    # A score with failed requests in it is not a model result; it must not reach the page.
    path = tmp_path / "model.json"
    path.write_text(json.dumps({
        "execution": {"suite_sha256": "current"}, "errors": 1,
        "results": [{"id": "one", "error": "timeout"}],
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="errors"):
        load_model_run(path, {"tests": [{"id": "one"}]}, "current")


def test_public_text_is_escaped_before_becoming_html():
    test = {
        "id": "one", "prompt": '<script>alert("untrusted")</script>',
        "rubric": {"required_behaviour": "answer", "must_mention": {"terms": [], "min_match": 0}},
    }
    before = copy.deepcopy(test)
    rendered = render_examples([test], [{"model": "mock-echo", "results": [{"id": "one", "passed": True}]}])
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered
    assert test == before


def test_public_numbers_in_both_records_match_committed_evidence():
    summary = json.loads((ROOT / "reports" / "public" / "summary.json").read_text(encoding="utf-8"))
    expected = public_numbers(summary)
    for path in (ROOT / "README.md", ROOT / "DIRECTION.md"):
        assert expected in path.read_text(encoding="utf-8")
