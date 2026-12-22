"""Evidence pages must refuse stale model runs and escape public text."""

import copy
import json
from pathlib import Path

import pytest

from scripts.build_public_demo import controls_block, load_model_run, public_numbers, render_examples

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


def test_an_incomplete_run_is_not_described_as_a_failed_preflight():
    from scripts.build_public_demo import attempt_heading

    summary = json.loads((ROOT / "reports" / "public" / "summary.json").read_text(encoding="utf-8"))
    old_attempt = ROOT / "reports" / "public" / "before" / "model_attempt.json"
    preflight = json.loads(old_attempt.read_text(encoding="utf-8"))
    assert preflight["status"] == "unavailable"
    assert attempt_heading(preflight).startswith("Failed local-model preflight")
    partial = {**preflight, "status": "incomplete", "error": "1 of 169 model requests failed; no score recorded"}
    assert attempt_heading(partial).startswith("Incomplete local-model run")
    text = public_numbers({**summary, "model_attempt": partial})
    assert "did not complete" in text and "unavailable" not in text
    assert "inference was unavailable" in public_numbers({**summary, "model_attempt": preflight})
    assert "NOT RUN" in public_numbers(summary)  # the current suite has no attempt


def test_rebuild_transcript_names_an_incomplete_run(tmp_path, monkeypatch):
    """End to end through build(): the generated transcript and docs, not only the helper."""
    import hashlib
    import shutil

    import scripts.build_public_demo as builder

    for folder in ("reports/public", "data/public"):
        shutil.copytree(ROOT / folder, tmp_path / folder)
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "public_demo.html", tmp_path / "scripts" / "public_demo.html")
    shutil.copy(ROOT / "README.md", tmp_path / "README.md")
    public = tmp_path / "reports" / "public"
    attempt = json.loads((public / "before" / "model_attempt.json").read_text(encoding="utf-8"))
    attempt.update(status="incomplete", error="1 of 169 model requests failed; no score recorded")
    attempt["execution"]["suite_sha256"] = hashlib.sha256((public / "06_suite.json").read_bytes()).hexdigest()
    (public / "model_attempt.json").write_text(json.dumps(attempt), encoding="utf-8")
    mined = (public / "mine.json").read_text(encoding="utf-8")
    # The mining stages are covered elsewhere; this test is about what the rebuild writes.
    monkeypatch.setattr(builder, "invoke_cli", lambda args, transcript: mined if args[0] == "mine" else "")
    monkeypatch.chdir(tmp_path)
    builder.build()
    transcript = (tmp_path / "docs" / "TRANSCRIPT.txt").read_text(encoding="utf-8")
    assert "Incomplete local-model run" in transcript
    assert "Failed local-model preflight" not in transcript
    assert "the run did not complete" in (tmp_path / "README.md").read_text(encoding="utf-8")


def test_public_text_is_escaped_before_becoming_html():
    test = {
        "id": "one", "prompt": '<script>alert("untrusted")</script>',
        "rubric": {"required_behaviour": "answer", "must_mention": {"terms": ["<b>term</b>"], "min_match": 1}},
    }
    before = copy.deepcopy(test)
    rendered = render_examples([test], [{"model": "mock-echo", "results": [{"id": "one", "passed": True}]}])
    assert "<script>" not in rendered and "<b>" not in rendered
    assert "&lt;script&gt;" in rendered
    assert test == before


def test_a_held_back_example_shows_its_reasons_and_no_verdict():
    test = {
        "id": "one", "prompt": "question", "held_back": ["passes a <stock> reply"],
        "rubric": {"required_behaviour": "answer", "must_mention": {"terms": [], "min_match": 0}},
    }
    rendered = render_examples([test], [{"model": "mock-echo", "results": []}])
    assert "Not run: passes a &lt;stock&gt; reply" in rendered
    assert "PASS" not in rendered and "FAIL" not in rendered


def test_readme_numbers_match_committed_evidence():
    summary = json.loads((ROOT / "reports" / "public" / "summary.json").read_text(encoding="utf-8"))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert public_numbers(summary) in readme
    assert controls_block(summary["controls"]) in readme
