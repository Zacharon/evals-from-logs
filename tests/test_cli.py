"""The command line, as a person or an agent would use it, in a real subprocess."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from evals_from_logs.cli import main

ROOT = Path(__file__).resolve().parent.parent


def write_log(path, n=12):
    topics = ["refund my box", "reset my password", "track my parcel"]
    answers = ["Refunds take 5 working days.", "Use the reset link on sign-in.", "Tracking is in your dispatch email."]
    with path.open("w", encoding="utf-8") as fh:
        for i in range(n):
            t = i % 3
            fh.write(json.dumps({"id": f"owner-{i}", "prompt": f"{topics[t]} {'please' * (i % 2)} {i}",
                                 "response": answers[t], "ts": "2026-01-01T00:00:00Z", "source": "owner"}) + "\n")
    return path


def test_mine_then_run_on_a_file_the_code_has_never_seen(tmp_path, capsys):
    # This is what the owner will do later: a new file, no code change.
    log = write_log(tmp_path / "owner.jsonl")
    out = tmp_path / "out"
    assert main(["mine", "--input", str(log), "--out", str(out), "--json"]) == 0
    mined = json.loads(capsys.readouterr().out)
    assert mined["stats"]["records"] == 12
    for name in ("01_dedupe", "02_pii_scrub", "03_clusters", "04_representatives", "05_rubrics", "06_suite"):
        assert (out / f"{name}.json").exists()
    assert main(["run", "--suite", mined["suite_path"], "--model", "mock-good", "--json"]) == 0
    run = json.loads(capsys.readouterr().out)
    assert run["tests"] == mined["stats"]["tests"]


def test_text_and_json_come_from_the_same_result(tmp_path, capsys):
    log = write_log(tmp_path / "owner.jsonl")
    main(["mine", "--input", str(log), "--out", str(tmp_path / "o"), "--json"])
    mined = json.loads(capsys.readouterr().out)
    main(["mine", "--input", str(log), "--out", str(tmp_path / "o")])
    text = capsys.readouterr().out
    assert f"tests written:         {mined['stats']['tests']}" in text
    main(["run", "--suite", mined["suite_path"], "--model", "mock-bad", "--json"])
    run = json.loads(capsys.readouterr().out)
    main(["run", "--suite", mined["suite_path"], "--model", "mock-bad"])
    text = capsys.readouterr().out
    assert f"passed {run['passed']} of {run['tests']}" in text


def test_tiny_inputs_work(tmp_path, capsys):
    for n in (1, 2, 3):
        log = write_log(tmp_path / f"n{n}.jsonl", n=n)
        assert main(["mine", "--input", str(log), "--out", str(tmp_path / f"o{n}"), "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["stats"]["records"] == n


def test_multiple_inputs_are_combined(tmp_path, capsys):
    a = write_log(tmp_path / "a.jsonl", n=3)
    b = tmp_path / "b.jsonl"
    b.write_text('{"id":"other-1","prompt":"cancel my plan","response":"Done."}\n', encoding="utf-8")
    assert main(["mine", "--input", str(a), str(b), "--out", str(tmp_path / "o"), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["stats"]["records"] == 4


def test_missing_input_exits_non_zero_with_a_readable_message(tmp_path, capsys):
    assert main(["mine", "--input", str(tmp_path / "nope.jsonl")]) == 1
    assert "input file not found" in capsys.readouterr().err


def test_error_in_json_mode_is_json(tmp_path, capsys):
    assert main(["mine", "--input", str(tmp_path / "nope.jsonl"), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False and "not found" in payload["error"]


def test_bad_line_names_the_line(tmp_path, capsys):
    log = tmp_path / "bad.jsonl"
    log.write_text('{"id":"1","prompt":"p","response":"r"}\n{oops\n', encoding="utf-8")
    assert main(["mine", "--input", str(log)]) == 1
    assert "bad.jsonl line 2" in capsys.readouterr().err
    assert main(["mine", "--input", str(log), "--skip-invalid", "--out", str(tmp_path / "o"), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["stats"]["skipped"] == 1


def test_mine_preserves_unicode_separators_inside_jsonl_strings(tmp_path, capsys):
    log = tmp_path / "synthetic.jsonl"
    prompt = "How do I pause?\u2028On the next cycle.\u0085Please confirm."
    log.write_text(
        json.dumps({"id": "synthetic-1", "prompt": prompt, "response": "Pause it next cycle."}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    out = tmp_path / "out"
    assert main(["mine", "--input", str(log), "--out", str(out), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["stats"]["records"] == 1
    records = json.loads((out / "02_pii_scrub.json").read_text(encoding="utf-8"))["records"]
    assert records[0]["prompt"] == prompt


def test_duplicate_diagnostics_reference_both_locations_without_repeating_id(tmp_path, capsys):
    id_value = "synthetic-duplicate-value"
    a = tmp_path / "first.jsonl"
    b = tmp_path / "second.jsonl"
    row = json.dumps({"id": id_value, "prompt": "Pause my next cycle.", "response": "Use settings."})
    a.write_text("\n" + row + "\n", encoding="utf-8")
    b.write_text(row + "\n", encoding="utf-8")
    out = tmp_path / "out"
    args = ["mine", "--input", str(a), str(b), "--out", str(out), "--json"]
    assert main(args) == 1
    error = json.loads(capsys.readouterr().out)["error"]
    assert "second.jsonl line 1" in error and "first.jsonl line 2" in error
    assert id_value not in error
    assert not out.exists()

    assert main([*args, "--skip-invalid"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["skipped_lines"] == [{
        "file": "second.jsonl",
        "line": 1,
        "reason": "duplicate id (first seen in first.jsonl line 2)",
    }]
    assert result["stats"]["records"] == 1


def test_over_nested_input_follows_the_invalid_line_policy(tmp_path, capsys):
    log = tmp_path / "synthetic.jsonl"
    row = '{"id":"synthetic-1","prompt":"Pause my next cycle.","response":"Use settings."}'
    log.write_text(row + "\n" + "[" * 30_000 + "]" * 30_000 + "\n", encoding="utf-8")
    out = tmp_path / "out"
    args = ["mine", "--input", str(log), "--out", str(out), "--json"]
    assert main(args) == 1
    assert "synthetic.jsonl line 2: JSON nesting is too deep" in json.loads(capsys.readouterr().out)["error"]
    assert not out.exists()
    assert main([*args, "--skip-invalid"]) == 0
    skipped = json.loads(capsys.readouterr().out)["skipped_lines"]
    assert skipped == [{"file": "synthetic.jsonl", "line": 2, "reason": "JSON nesting is too deep"}]


def test_missing_suite_and_bad_suite(tmp_path, capsys):
    assert main(["run", "--suite", str(tmp_path / "nope.json"), "--model", "mock-good"]) == 1
    assert "cannot read suite" in capsys.readouterr().err
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    assert main(["run", "--suite", str(bad), "--model", "mock-good"]) == 1
    assert "not valid JSON" in capsys.readouterr().err


def test_llm_model_without_config_is_a_clear_error(monkeypatch, capsys):
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    suite = str(ROOT / "baseline" / "handwritten_suite.json")
    assert main(["run", "--suite", suite, "--model", "llm"]) == 1
    assert "LLM_BASE_URL" in capsys.readouterr().err


def test_llm_unreachable_on_every_test_exits_non_zero(monkeypatch, capsys):
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_MODEL", "m")
    import evals_from_logs.models as models

    original = models.LLMModel.__init__

    def short_timeout(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self.timeout = 0.5

    monkeypatch.setattr(models.LLMModel, "__init__", short_timeout)
    suite = str(ROOT / "baseline" / "handwritten_suite.json")
    assert main(["run", "--suite", suite, "--model", "llm"]) == 1
    assert "every test failed" in capsys.readouterr().err


def test_report_without_a_summary_explains_what_to_do(tmp_path, capsys):
    assert main(["report", "--dir", str(tmp_path)]) == 1
    assert "python demo.py" in capsys.readouterr().err


def test_run_as_a_module_in_a_subprocess(tmp_path):
    log = write_log(tmp_path / "owner.jsonl")
    done = subprocess.run(
        [sys.executable, "-m", "evals_from_logs", "mine", "--input", str(log), "--out", str(tmp_path / "o"), "--json"],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["stats"]["records"] == 12
    bad = subprocess.run(
        [sys.executable, "-m", "evals_from_logs", "run", "--suite", "x", "--model", "not-a-model"],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )
    assert bad.returncode != 0 and "invalid choice" in bad.stderr


@pytest.mark.parametrize("name", ["data/synthetic_logs.jsonl", "data/sibling_logs/sql-guardrail.queries.jsonl"])
def test_output_is_byte_identical_across_hash_seeds(tmp_path, name):
    # String hashing differs per process, so this catches any reliance on set order.
    outputs = []
    for hash_seed in ("1", "2", "3"):
        out = tmp_path / hash_seed
        done = subprocess.run(
            [sys.executable, "-m", "evals_from_logs", "mine", "--input", name, "--out", str(out), "--json"],
            cwd=ROOT, capture_output=True, text=True, timeout=180, env={**os.environ, "PYTHONHASHSEED": hash_seed},
        )
        assert done.returncode == 0, done.stderr
        outputs.append({p.name: p.read_bytes() for p in sorted(out.iterdir())})
    assert outputs[0] == outputs[1] == outputs[2]


@pytest.mark.parametrize("command", [["mine", "--help"], ["run", "--help"], ["report", "--help"]])
def test_help_works(command, capsys):
    with pytest.raises(SystemExit) as exc:
        main(command)
    assert exc.value.code == 0
    assert "--json" in capsys.readouterr().out


def test_cut_off_emoji_is_a_bad_line_not_a_traceback(tmp_path, capsys):
    # Real logs hold emoji cut in half, which arrive as a lone surrogate escape.
    # It cannot be written as UTF-8, so it must fail as a named line before any artifact is written.
    log = write_log(tmp_path / "owner.jsonl")
    with log.open("a", encoding="utf-8") as fh:
        fh.write('{"id":"cut","prompt":"refund my box \\ud83d","response":"ok"}\n')
    out = tmp_path / "o"
    assert main(["mine", "--input", str(log), "--out", str(out)]) == 1
    error = capsys.readouterr().err
    assert "owner.jsonl line 13" in error and "surrogate" in error
    assert not out.exists()
    assert main(["mine", "--input", str(log), "--skip-invalid", "--out", str(out), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["stats"]["skipped"] == 1


def test_mine_refuses_to_erase_review_decisions(tmp_path, capsys):
    log = write_log(tmp_path / "owner.jsonl")
    out = tmp_path / "out"
    mine_args = ["mine", "--input", str(log), "--out", str(out)]
    assert main(mine_args + ["--json"]) == 0
    suite_file = Path(json.loads(capsys.readouterr().out)["suite_path"])
    assert main(mine_args) == 0  # output nobody has reviewed may be regenerated
    capsys.readouterr()
    test_id = json.loads(suite_file.read_text(encoding="utf-8"))["tests"][0]["id"]
    assert main([
        "review", "--suite", str(suite_file), "--id", test_id, "--decision", "reject",
        "--expected", hashlib.sha256(suite_file.read_bytes()).hexdigest(),
        "--reviewer", "automated test fixture", "--note", "not human grading",
    ]) == 0
    capsys.readouterr()
    reviewed = {p.name: p.read_bytes() for p in out.iterdir()}
    assert main(mine_args) == 1
    assert "review decisions" in capsys.readouterr().err
    assert {p.name: p.read_bytes() for p in out.iterdir()} == reviewed


def test_mine_refuses_an_unreadable_suite_that_holds_review_decisions(tmp_path, capsys):
    # One stray byte makes the suite unparseable, but its decisions are still recoverable by hand.
    log = write_log(tmp_path / "owner.jsonl")
    out = tmp_path / "out"
    mine_args = ["mine", "--input", str(log), "--out", str(out)]
    assert main(mine_args) == 0
    capsys.readouterr()
    suite_file = out / "06_suite.json"
    test_id = json.loads(suite_file.read_text(encoding="utf-8"))["tests"][0]["id"]
    assert main([
        "review", "--suite", str(suite_file), "--id", test_id, "--decision", "accept",
        "--expected", hashlib.sha256(suite_file.read_bytes()).hexdigest(),
        "--reviewer", "automated test fixture", "--note", "not human grading",
    ]) == 0
    capsys.readouterr()
    with suite_file.open("ab") as fh:
        fh.write(b"{")
    damaged = {p.name: p.read_bytes() for p in out.iterdir()}
    assert main(mine_args) == 1
    assert "review decisions" in capsys.readouterr().err
    assert {p.name: p.read_bytes() for p in out.iterdir()} == damaged


def write_suite_text(tmp_path, change) -> Path:
    suite = json.loads((ROOT / "baseline" / "handwritten_suite.json").read_text(encoding="utf-8"))
    text = change(suite)
    path = tmp_path / "suite.json"
    path.write_text(text if isinstance(text, str) else json.dumps(suite), encoding="utf-8")
    return path


def test_run_refuses_a_weight_too_large_for_a_float(tmp_path, capsys):
    def huge_integer(suite):
        suite["tests"][0]["weight"] = 0
        return json.dumps(suite).replace('"weight": 0', '"weight": 1' + "0" * 400, 1)

    path = write_suite_text(tmp_path, huge_integer)
    assert main(["run", "--suite", str(path), "--model", "mock-echo", "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False and "weight" in payload["error"]


@pytest.mark.parametrize("reject_second", [False, True])
def test_large_weights_give_a_finite_rate_and_can_still_be_reviewed(tmp_path, capsys, reject_second):
    # Each weight is a valid float, but their sum overflows. The rate must stay finite,
    # and a reviewer must still be able to reject a test in such a suite.
    def large(suite):
        suite["tests"] = suite["tests"][:2]
        for test in suite["tests"]:
            test["weight"] = 1e308

    path = write_suite_text(tmp_path, large)
    if reject_second:
        second = json.loads(path.read_text(encoding="utf-8"))["tests"][1]["id"]
        assert main([
            "review", "--suite", str(path), "--id", second, "--decision", "reject",
            "--expected", hashlib.sha256(path.read_bytes()).hexdigest(),
            "--reviewer", "automated test fixture", "--note", "not human grading",
        ]) == 0
        capsys.readouterr()
    assert main(["run", "--suite", str(path), "--model", "mock-echo", "--json"]) == 0
    run = json.loads(capsys.readouterr().out)
    assert run["skipped_rejected"] == (1 if reject_second else 0)
    rate = run["traffic_weighted_pass_rate"]
    assert isinstance(rate, float) and 0.0 <= rate <= 1.0


def test_ordinary_weights_give_the_same_rounded_rate_as_plain_division(tmp_path, capsys):
    # Scaling must be a fallback for sums that overflow, not a change to ordinary scores.
    suite = {"schema_version": 1, "suite": "rounding", "status": "DRAFT", "tests": [
        {"id": "pass", "prompt": "hello", "weight": 13, "rubric": {"required_behaviour": "any"}},
        {"id": "fail", "prompt": "fail-me", "weight": 19, "rubric": {
            "required_behaviour": "any", "forbidden_patterns": [{"pattern": "fail-me", "why": "fixture"}]}},
    ]}
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(suite), encoding="utf-8")
    assert main(["run", "--suite", str(path), "--model", "mock-echo", "--json"]) == 0
    run = json.loads(capsys.readouterr().out)
    assert run["passed"] == 1
    assert run["traffic_weighted_pass_rate"] == round(13 / (13 + 19), 4) == 0.4062


def test_deeply_nested_damaged_suite_is_a_readable_json_error(tmp_path, capsys):
    log = write_log(tmp_path / "owner.jsonl")
    out = tmp_path / "out"
    out.mkdir()
    damaged = b'{"review_history":[{"test_id":"x"}],"damaged":' + b"[" * 5000
    (out / "06_suite.json").write_bytes(damaged)
    assert main(["mine", "--input", str(log), "--out", str(out), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False and "cannot be read" in payload["error"]
    assert (out / "06_suite.json").read_bytes() == damaged


@pytest.mark.parametrize("damaged", [
    b"{",  # unreadable, with no sign of decisions
    b'{"schema_version": 1, "\\u0072eview_history": [{"test_id": "x"}]',  # decisions under escaped keys
])
def test_mine_refuses_any_suite_it_cannot_read(tmp_path, capsys, damaged):
    # A guard that guesses from damaged text can miss decisions, so an unreadable suite is never overwritten.
    log = write_log(tmp_path / "owner.jsonl")
    out = tmp_path / "out"
    out.mkdir()
    (out / "06_suite.json").write_bytes(damaged)
    assert main(["mine", "--input", str(log), "--out", str(out)]) == 1
    assert "cannot be read" in capsys.readouterr().err
    assert [p.name for p in out.iterdir()] == ["06_suite.json"]
    assert (out / "06_suite.json").read_bytes() == damaged


def test_run_refuses_a_blank_required_term(tmp_path, capsys):
    def blank_term(suite):
        suite["tests"][0]["rubric"]["must_mention"] = {"terms": [""], "min_match": 1}

    path = write_suite_text(tmp_path, blank_term)
    assert main(["run", "--suite", str(path), "--model", "mock-echo"]) == 1
    assert "blank" in capsys.readouterr().err


def test_suite_that_is_not_utf8_is_a_readable_error(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"\xff")
    assert main(["run", "--suite", str(bad), "--model", "mock-echo"]) == 1
    assert "not UTF-8" in capsys.readouterr().err


@pytest.mark.parametrize("weight", ["abc", -1, True, None])
def test_run_refuses_a_bad_weight_with_a_readable_message(tmp_path, capsys, weight):
    suite = json.loads((ROOT / "baseline" / "handwritten_suite.json").read_text(encoding="utf-8"))
    suite["tests"][0]["weight"] = weight
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(suite), encoding="utf-8")
    assert main(["run", "--suite", str(path), "--model", "mock-echo"]) == 1
    assert "weight" in capsys.readouterr().err


@pytest.mark.parametrize("command,expected", [
    (["review", "--help"], "suite file to change"),
    (["gate", "--help"], "stored run to compare against"),
])
def test_review_and_gate_help_describe_their_arguments(command, expected, capsys):
    with pytest.raises(SystemExit) as exc:
        main(command)
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert expected in out and "print JSON" in out
