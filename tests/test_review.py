"""Local review decisions preserve receipts and refuse unsafe edits atomically."""

import copy
import hashlib
import json
from pathlib import Path

import pytest

from evals_from_logs.cli import main


@pytest.fixture
def suite_path(tmp_path):
    source = Path("baseline/handwritten_suite.json")
    path = tmp_path / "suite.json"
    path.write_bytes(source.read_bytes())
    return path


def review_args(path: Path, decision: str = "accept", **changes) -> list[str]:
    suite = json.loads(path.read_text(encoding="utf-8"))
    values = {
        "suite": str(path), "id": suite["tests"][0]["id"], "decision": decision,
        "expected": hashlib.sha256(path.read_bytes()).hexdigest(),
        "reviewer": "automated test fixture", "note": "not human grading",
    }
    values.update(changes)
    args = ["review"]
    for key, value in values.items():
        args.extend(["--" + key, value])
    return args


@pytest.mark.parametrize("decision", ["accept", "edit", "reject"])
@pytest.mark.parametrize("as_json", [False, True])
def test_review_saves_decision_and_receipt(suite_path, tmp_path, capsys, decision, as_json):
    before = json.loads(suite_path.read_text(encoding="utf-8"))["tests"][0]
    args = review_args(suite_path, decision)
    rubric = copy.deepcopy(before["rubric"])
    if decision == "edit":
        rubric["required_behaviour"] = "ask_for_details"
        replacement = tmp_path / "rubric.json"
        replacement.write_text(json.dumps(rubric), encoding="utf-8")
        args.extend(["--rubric", str(replacement)])
    if as_json:
        args.append("--json")
    assert main(args) == 0
    saved = json.loads(suite_path.read_text(encoding="utf-8"))
    assert saved["tests"][0]["review_status"] == decision
    assert saved["tests"][0]["rubric"] == rubric
    history = saved["review_history"]
    assert len(history) == 1
    assert history[0]["before"] == before
    assert history[0]["after"] == saved["tests"][0]
    assert history[0]["revision"] == args[args.index("--expected") + 1]
    assert history[0]["reviewer"] == "automated test fixture"
    digest = hashlib.sha256(suite_path.read_bytes()).hexdigest()
    output = capsys.readouterr().out
    if as_json:
        assert json.loads(output) == {"id": before["id"], "decision": decision, "revision": digest}
    else:
        assert f"Recorded {decision}" in output
        assert digest in output
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("changes,message", [
    ({"id": "unknown"}, "exactly one test"),
    ({"expected": "0" * 64}, "stale suite"),
    ({"decision": "edit"}, "edit requires --rubric"),
    ({"rubric": "unused.json"}, "--rubric requires edit"),
])
def test_review_refuses_invalid_request_without_writing(suite_path, tmp_path, capsys, changes, message):
    before = suite_path.read_bytes()
    assert main(review_args(suite_path, **changes)) == 1
    assert message in capsys.readouterr().err
    assert suite_path.read_bytes() == before
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("rubric", [
    {}, {"required_behaviour": "invented"},
    {"required_behaviour": []},
    {"required_behaviour": "answer", "must_mention": []},
    {"required_behaviour": "answer", "must_mention": {"terms": [4], "min_match": 1}},
    {"required_behaviour": "answer", "must_mention": {"terms": [], "min_match": 1}},
    {"required_behaviour": "answer", "forbidden_patterns": [{"pattern": "["}]},
    {"required_behaviour": "answer", "forbidden_patterns": None},
    {"required_behaviour": "answer", "forbidden_patterns": [{"pattern": "valid", "why": 1}]},
])
def test_review_refuses_invalid_rubric_without_writing(suite_path, tmp_path, capsys, rubric):
    replacement = tmp_path / "rubric.json"
    replacement.write_text(json.dumps(rubric), encoding="utf-8")
    before = suite_path.read_bytes()
    assert main(review_args(suite_path, "edit", rubric=str(replacement))) == 1
    error = capsys.readouterr().err
    assert "rubric" in error or "bad forbidden pattern" in error
    assert suite_path.read_bytes() == before
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("content", [None, "{"])
def test_review_refuses_missing_or_malformed_edit_file(suite_path, tmp_path, capsys, content):
    replacement = tmp_path / "rubric.json"
    if content is not None:
        replacement.write_text(content, encoding="utf-8")
    before = suite_path.read_bytes()
    assert main(review_args(suite_path, "edit", rubric=str(replacement)) + ["--json"]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False
    assert suite_path.read_bytes() == before


@pytest.mark.parametrize("failure", ["stale", "replace", "write"])
def test_review_cleans_temp_on_failure(suite_path, tmp_path, capsys, monkeypatch, failure):
    import evals_from_logs.review as module

    before = suite_path.read_bytes()
    args = review_args(suite_path)
    newer = before + b" \n"
    if failure == "stale":
        original = module.validate_suite
        calls = 0

        def concurrent_edit(suite):
            nonlocal calls
            calls += 1
            if calls == 2:
                suite_path.write_bytes(newer)
            return original(suite)

        monkeypatch.setattr(module, "validate_suite", concurrent_edit)
    elif failure == "replace":
        def failed_replace(*args):
            raise OSError("fixture replacement failed")

        monkeypatch.setattr(module.os, "replace", failed_replace)
    else:
        original_temp = module.tempfile.NamedTemporaryFile

        class FailedWriter:
            def __enter__(self):
                self.stream = original_temp(mode="wb", dir=tmp_path, suffix=".tmp", delete=False)
                self.name = self.stream.name
                return self

            def write(self, payload):
                self.stream.write(payload[:10])
                raise OSError("fixture partial write")

            def __exit__(self, *args):
                self.stream.close()

        monkeypatch.setattr(module.tempfile, "NamedTemporaryFile", lambda **kwargs: FailedWriter())
    assert main(args) == 1
    assert "error:" in capsys.readouterr().err
    assert suite_path.read_bytes() == (newer if failure == "stale" else before)
    assert not list(tmp_path.glob("*.tmp"))


def test_rejected_tests_are_not_sent_to_model(suite_path, tmp_path, capsys, monkeypatch):
    import evals_from_logs.cli as cli

    suite = json.loads(suite_path.read_text(encoding="utf-8"))
    rejected = suite["tests"][0]
    assert main(review_args(suite_path, "reject")) == 0
    capsys.readouterr()
    prompts = []

    class RecordingModel:
        name = "fixture"

        def complete(self, prompt):
            prompts.append(prompt)
            return "Fixture answer"

    monkeypatch.setattr(cli, "get_model", lambda name: RecordingModel())
    out = tmp_path / "run.json"
    assert main(["run", "--suite", str(suite_path), "--model", "mock-echo", "--out", str(out), "--json"]) == 0
    run = json.loads(capsys.readouterr().out)
    assert run["tests"] == len(suite["tests"]) - 1
    assert len(prompts) == run["tests"]
    assert rejected["id"] not in [row["id"] for row in run["results"]]
    assert rejected["prompt"] not in prompts
    assert json.loads(out.read_text(encoding="utf-8")) == run


def test_all_rejected_tests_refuse_run_without_creating_output(suite_path, tmp_path, capsys, monkeypatch):
    import evals_from_logs.cli as cli

    suite = json.loads(suite_path.read_text(encoding="utf-8"))
    for test in suite["tests"]:
        assert main(review_args(suite_path, "reject", id=test["id"])) == 0
    capsys.readouterr()

    class UnexpectedModel:
        name = "fixture"

        def complete(self, prompt):
            pytest.fail("all rejected tests must skip model calls")

    monkeypatch.setattr(cli, "get_model", lambda name: UnexpectedModel())
    out = tmp_path / "run.json"
    assert main(["run", "--suite", str(suite_path), "--model", "mock-echo", "--out", str(out)]) == 1
    assert "no runnable tests remain" in capsys.readouterr().err
    assert not out.exists()
