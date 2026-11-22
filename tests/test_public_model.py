"""A listed model is not a successful run; failures get separate evidence."""

import json
import urllib.error

import pytest

from evals_from_logs.errors import ModelError
from scripts import run_public_model as runner


@pytest.fixture
def local_run(tmp_path, monkeypatch):
    suite = tmp_path / "suite.json"
    suite.write_text(json.dumps({
        "schema_version": 1, "suite": "fixture", "status": "DRAFT",
        "tests": [{"id": "one", "prompt": "Hello", "rubric": {"required_behaviour": "answer"}}],
    }), encoding="utf-8")
    installed = {"name": "fixture", "digest": "fixture-digest", "details": {"family": "fixture"}}
    monkeypatch.setattr(runner, "read_ollama", lambda resource: {"models": [installed]} if resource == "tags" else {"version": "fixture-version"})
    return ["--model", "fixture", "--suite", str(suite), "--out", str(tmp_path / "model.json")]


def test_unresponsive_model_writes_unavailable_record_without_a_score(local_run, tmp_path, monkeypatch):
    def unavailable(self, prompt):
        raise ModelError("fixture timeout")

    monkeypatch.setattr(runner.LLMModel, "complete", unavailable)
    assert runner.main(local_run) == 1
    attempt = json.loads((tmp_path / "model_attempt.json").read_text(encoding="utf-8"))
    assert attempt["status"] == "unavailable"
    assert attempt["intended_tests"] == 1
    assert attempt["error"] == "fixture timeout"
    assert "pass_rate" not in attempt
    assert not (tmp_path / "model.json").exists()


def test_responsive_model_uses_shared_grader_and_records_identity(local_run, tmp_path, monkeypatch):
    monkeypatch.setattr(runner.LLMModel, "complete", lambda self, prompt: "Fixture answer")
    assert runner.main(local_run) == 0
    run = json.loads((tmp_path / "model.json").read_text(encoding="utf-8"))
    assert run["passed"] == run["tests"] == 1
    assert run["execution"]["model_digest"] == "fixture-digest"
    assert run["execution"]["ollama_version"] == "fixture-version"
    assert run["execution"]["max_tokens"] == 256
    assert run["execution"]["suite_sha256"]


def test_cloud_model_is_refused_before_inference(local_run, monkeypatch):
    monkeypatch.setattr(runner, "read_ollama", lambda resource: {"models": [{"name": "fixture", "remote_host": "https://example.com"}]})
    with pytest.raises(SystemExit) as exc:
        runner.main(local_run)
    assert exc.value.code == 2


def test_live_run_aborts_after_three_consecutive_errors(monkeypatch):
    def unavailable(self, prompt):
        raise ModelError("fixture timeout")

    monkeypatch.setattr(runner.LLMModel, "complete", unavailable)
    model = runner.ProgressModel("fixture", 4, 256)
    for _ in range(2):
        with pytest.raises(ModelError):
            model.complete("Hello")
    with pytest.raises(runner.RunUnavailable, match="three consecutive"):
        model.complete("Hello")
    assert model.completed == 3
    assert len(model.events) == 3


def test_a_model_error_mid_run_writes_no_score(tmp_path, monkeypatch):
    """A run with inference errors is incomplete evidence, so it must not become model.json."""
    suite = tmp_path / "suite.json"
    suite.write_text(json.dumps({
        "schema_version": 1, "suite": "fixture", "status": "DRAFT",
        "tests": [{"id": tid, "prompt": tid, "rubric": {"required_behaviour": "any"}} for tid in ("one", "two")],
    }), encoding="utf-8")
    installed = {"name": "fixture", "digest": "fixture-digest", "details": {}}
    monkeypatch.setattr(runner, "read_ollama", lambda resource: {"models": [installed]} if resource == "tags" else {"version": "v"})

    def flaky(self, prompt):
        if prompt == "one":
            raise ModelError("simulated timeout")
        return "a reply"

    monkeypatch.setattr(runner.LLMModel, "complete", flaky)
    assert runner.main(["--model", "fixture", "--suite", str(suite), "--out", str(tmp_path / "model.json")]) == 1
    assert not (tmp_path / "model.json").exists()
    attempt = json.loads((tmp_path / "model_attempt.json").read_text(encoding="utf-8"))
    assert attempt["status"] == "incomplete"
    assert "pass_rate" not in attempt
    assert attempt["errors"] == 1 and attempt["intended_tests"] == 2


@pytest.mark.parametrize("limit", ["0", "-5"])
def test_invalid_output_cap_is_refused_before_any_request(local_run, monkeypatch, limit):
    calls = []
    monkeypatch.setattr(runner, "read_ollama", lambda resource: calls.append(resource) or {})
    monkeypatch.setattr(runner.LLMModel, "complete", lambda self, prompt: calls.append(prompt) or "OK")
    with pytest.raises(SystemExit) as exc:
        runner.main(local_run + ["--max-tokens", limit])
    assert exc.value.code == 2
    assert calls == []


def test_unreachable_server_is_a_readable_error_and_writes_nothing(local_run, tmp_path, monkeypatch, capsys):
    """No Ollama on the machine is the usual case for a reader; it must not be a traceback."""
    def refused(resource):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(runner, "read_ollama", refused)
    assert runner.main(local_run) == 1
    assert "could not reach Ollama" in capsys.readouterr().err
    assert not (tmp_path / "model.json").exists()
    assert not (tmp_path / "model_attempt.json").exists()
