"""The gate pairs two runs test by test, says how sure it is, and refuses bad comparisons."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from evals_from_logs.cli import main
from evals_from_logs.gate import bootstrap_interval, compare, decide, mcnemar_p

ROOT = Path(__file__).resolve().parent.parent


def make_run(verdicts: str, **changes) -> dict:
    """One letter per test: P passed, F failed."""
    run = {
        "suite": "test", "suite_fingerprint": "abc", "grading_version": 1, "model": "m",
        "tests": len(verdicts), "passed": verdicts.count("P"), "errors": 0,
        "results": [
            {"id": f"t{i}", "passed": letter == "P", "checks": [{"check": "must_mention", "passed": letter == "P"}]}
            for i, letter in enumerate(verdicts)
        ],
    }
    return {**run, **changes}


def row(test_id: str, **changes) -> dict:
    return {"id": test_id, "passed": True, "checks": [{"check": "behaviour", "passed": True}], **changes}


def write(path: Path, content) -> str:
    path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return str(path)


def run_gate(tmp_path, before, after, *extra) -> int:
    return main(["gate", "--baseline", write(tmp_path / "a.json", before), "--current", write(tmp_path / "b.json", after), *extra])


# ---- the comparison


def test_equal_pass_rates_do_not_hide_what_broke():
    """The old gate compared two rates. These are both 50%, and every test changed."""
    result = compare(make_run("PPPPPFFFFF"), make_run("FFFFFPPPPP"))
    assert result["baseline"]["pass_rate"] == result["current"]["pass_rate"] == 0.5
    assert [row["id"] for row in result["newly_failing"]] == ["t0", "t1", "t2", "t3", "t4"]
    assert result["newly_failing"][0]["failed_checks"] == ["must_mention"]
    assert result["newly_passing"] == ["t5", "t6", "t7", "t8", "t9"]
    assert result["verdict"] == "no clear difference" and result["ok"]


def test_results_are_paired_by_id_not_by_position():
    after = make_run("PF")
    after["results"].reverse()
    result = compare(make_run("PF"), after)
    assert result["newly_failing"] == [] and result["newly_passing"] == []
    assert result["unchanged"] == {"passing": 1, "failing": 1}


@pytest.mark.parametrize("broke,fixed,p", [(0, 0, 1.0), (0, 5, 0.0625), (6, 0, 0.03125), (1, 9, 0.021484375), (5, 5, 1.0), (3, 12, 0.03515625)])
def test_mcnemar_matches_hand_computed_binomial_tails(broke, fixed, p):
    assert mcnemar_p(broke, fixed) == mcnemar_p(fixed, broke) == p


def test_a_tiny_p_value_is_not_reported_as_zero(tmp_path, capsys):
    """22 broke and 1 fixed gives p = 0.0000057. Rounded to 4 places it used to print "p = 0.0"."""
    before, after = make_run("P" * 22 + "F" + "P" * 7), make_run("F" * 22 + "P" + "P" * 7)
    assert compare(before, after)["p_value"] == 5.722e-06
    assert run_gate(tmp_path, before, after) == 1
    assert "p under 0.0001" in capsys.readouterr().out


@pytest.mark.parametrize("broke,fixed,verdict", [
    (0, 0, "no clear difference"), (5, 0, "can't tell"), (0, 5, "can't tell"),
    (6, 0, "worse"), (0, 6, "better"), (5, 1, "no clear difference"), (12, 3, "worse"), (3, 12, "better"),
])
def test_verdicts(broke, fixed, verdict):
    assert decide(broke, fixed)[0] == verdict


def test_interval_is_paired_repeatable_and_covers_the_difference():
    differences = [1] * 12 + [-1] * 3 + [0] * 85
    low, high = bootstrap_interval(differences)
    assert 0 < low < 0.09 < high
    # The textbook standard error of a paired difference gives nearly the same width.
    # Treating the runs as two separate samples of 100 would be about twice as wide.
    error = ((15 / 100 - 0.09**2) / 100) ** 0.5
    assert high - low == pytest.approx(2 * 1.96 * error, rel=0.1)
    # Verdicts only give -1, 0 or 1, which can hide a random seed by rounding. A wide spread cannot.
    assert bootstrap_interval(list(range(50))) == bootstrap_interval(list(range(50)))


# ---- the decision, through the command line


def test_a_worse_run_is_blocked_and_the_broken_tests_are_named(tmp_path, capsys):
    assert run_gate(tmp_path, make_run("P" * 10), make_run("F" * 6 + "P" * 4)) == 1
    out = capsys.readouterr().out
    assert "Gate BLOCKED: worse" in out and "t0 (must_mention)" in out


@pytest.mark.parametrize("before,after,verdict", [
    ("F" * 6 + "P" * 4, "P" * 10, "better"), ("PF" * 5, "PF" * 5, "no clear difference"), ("PPPP", "FPPP", "can't tell"),
])
def test_other_verdicts_pass(tmp_path, capsys, before, after, verdict):
    assert run_gate(tmp_path, make_run(before), make_run(after), "--json") == 0
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] is True and result["verdict"] == verdict


def test_one_must_pass_failure_blocks_even_when_the_run_is_better(tmp_path, capsys):
    critical = write(tmp_path / "critical.txt", "# must never break\nt0  # refunds\n\nt1\n")
    before, after = make_run("PF" + "F" * 8), make_run("FF" + "P" * 8)
    assert run_gate(tmp_path, before, after) == 0
    capsys.readouterr()
    assert run_gate(tmp_path, before, after, "--must-pass", critical, "--json") == 1
    result = json.loads(capsys.readouterr().out)
    assert result["verdict"] == "better" and result["ok"] is False
    # t1 already failed before the change, so the change is not to blame. It is still shown.
    assert result["must_pass"] == {"tests": 2, "newly_failing": ["t0"], "failing_in_both": ["t1"]}


def test_a_typo_in_the_must_pass_list_is_refused(tmp_path, capsys):
    critical = write(tmp_path / "critical.txt", "t0\nt99\n")
    assert run_gate(tmp_path, make_run("PP"), make_run("PP"), "--must-pass", critical) == 2
    assert "t99" in capsys.readouterr().err


@pytest.mark.parametrize("text", ["", "\n\n", "# t0\n  # t1\n"])
def test_a_must_pass_list_that_names_no_test_is_refused(tmp_path, capsys, text):
    """An empty list protects nothing, and it would look exactly like a pass."""
    critical = write(tmp_path / "critical.txt", text)
    assert run_gate(tmp_path, make_run("PP"), make_run("FP"), "--must-pass", critical) == 2
    assert "names no test" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["", "  "])
def test_an_empty_must_pass_argument_is_refused(tmp_path, capsys, name):
    """An unset variable in a CI script must not switch the protection off."""
    assert run_gate(tmp_path, make_run("PP"), make_run("FP"), "--must-pass", name) == 2
    assert "--must-pass is empty" in capsys.readouterr().err


def test_dropping_the_same_tests_from_both_files_is_refused(tmp_path, capsys):
    """Both files keep one test that newly fails, which alone is "can't tell" and would pass."""
    before, after = make_run("P" * 60), make_run("F" * 60)
    before["results"], after["results"] = before["results"][:1], after["results"][:1]
    assert run_gate(tmp_path, before, after) == 2
    assert "says tests: 60, but its results give 1" in capsys.readouterr().err


def test_a_settings_change_is_named(tmp_path, capsys):
    before = make_run("PP", settings={"model": "m", "system": None, "seed": 0})
    after = make_run("PP", settings={"model": "m", "system": "Be brief.", "seed": 0})
    assert run_gate(tmp_path, before, after) == 0
    assert "Settings that differ: system" in capsys.readouterr().out


def test_latency_and_tokens_are_shown_side_by_side(tmp_path, capsys):
    def usage(ms, tokens):
        return {"latency_ms": {"p50": ms, "p95": ms * 2, "total": 0}, "output_tokens": {"p50": tokens, "p95": tokens, "total": tokens * 2}}

    assert run_gate(tmp_path, make_run("PP", usage=usage(1500, 80)), make_run("PP", usage=usage(3000, 200))) == 0
    out = capsys.readouterr().out
    assert "Latency per reply, 95th percentile: 3.0 s -> 6.0 s" in out and "Output tokens, total: 160 -> 400" in out


# ---- the job summary


def test_markdown_is_appended_and_survives_an_awkward_model_name(tmp_path):
    summary = tmp_path / "summary.md"
    summary.write_text("earlier step\n", encoding="utf-8")
    assert run_gate(tmp_path, make_run("P" * 8, model="a|b"), make_run("F" * 8), "--markdown", str(summary)) == 1
    text = summary.read_text(encoding="utf-8")
    assert text.startswith("earlier step\n") and "## Eval gate: BLOCKED, worse" in text
    assert "| t0 | must_mention |" in text and "a\\|b" in text


def test_a_refusal_also_reaches_the_job_summary(tmp_path):
    summary = tmp_path / "summary.md"
    assert run_gate(tmp_path, make_run("P"), make_run("P", grading_version=2), "--markdown", str(summary)) == 2
    assert "CANNOT COMPARE" in summary.read_text(encoding="utf-8")


@pytest.mark.parametrize("target", ["a.json", "b.json", "must.txt", "link.md"])
def test_the_summary_is_never_written_into_a_file_the_gate_reads(tmp_path, capsys, target):
    """Appending Markdown to the baseline would pass today and break every comparison after it."""
    must = write(tmp_path / "must.txt", "t0\n")
    write(tmp_path / "a.json", make_run("PP"))
    (tmp_path / "link.md").hardlink_to(tmp_path / "a.json")
    before = json.dumps(make_run("PP"))
    args = ["gate", "--baseline", str(tmp_path / "a.json"), "--current", write(tmp_path / "b.json", before)]
    assert main([*args, "--must-pass", must, "--markdown", str(tmp_path / target)]) == 2
    assert "is also an input" in capsys.readouterr().err
    assert (tmp_path / "a.json").read_text(encoding="utf-8") == (tmp_path / "b.json").read_text(encoding="utf-8") == before
    assert Path(must).read_text(encoding="utf-8") == "t0\n"


# ---- refusals


def old_run():
    run = make_run("PP")
    del run["suite_fingerprint"]
    return run


BAD_RUNS = [
    (make_run("PP", suite_fingerprint="other"), "used different tests"),
    (make_run("PP", grading_version=2), "different versions of the grader"),
    (old_run(), "written by an older version"),
    ({**make_run("PP"), "results": [row("t0"), {"id": "t1", "passed": None, "error": "timeout"}]}, "--resume"),
    ({**make_run("PP"), "results": [row("t0"), row("t9")]}, "same tests"),
    ({**make_run("PP"), "results": [row("t0"), row("t0")]}, "appears twice"),
    ({**make_run("PP"), "results": [row("t0", passed=1), row("t1")]}, "true or false"),
    ({**make_run("PP"), "results": [None]}, "string test id"),
    # A verdict that its own checks contradict, and totals the results do not add up to.
    ({**make_run("PP"), "results": [row("t0"), row("t1", checks=[{"check": "behaviour", "passed": False}])]}, "t1: 'passed' does not match"),
    ({**make_run("PP"), "results": [row("t0"), row("t1", checks=[])]}, "t1: 'passed' does not match"),
    ({**make_run("PP"), "results": [row("t0"), {"id": "t1", "passed": True}]}, "t1: 'passed' does not match"),
    (make_run("PP", tests=60), "says tests: 60, but its results give 2"),
    (make_run("PP", passed=1), "says passed: 1, but its results give 2"),
    (make_run("PP", errors=1), "says errors: 1, but its results give 0"),
    (make_run("PP", sample={"tests": 60, "of": 137, "seed": 0}), "says sample: 60, but its results give 2"),
    ({key: value for key, value in make_run("PP").items() if key != "tests"}, "says tests: None"),
    (json.dumps(make_run("PP")).replace('"passed": true', '"passed": false, "passed": true', 1), "'passed' appears twice"),
    ({**make_run("PP"), "results": [row("t0"), row("t1", checks=[{"passed": True}])]}, "t1: a check has no name"),
    ({**make_run("PP"), "results": [row("t0"), row("t1", checks=[{"check": ["x"], "passed": True}])]}, "t1: a check has no name"),
    (make_run("PP", pass_rate=0.5), "says pass_rate: 0.5, but its results give 1.0"),
    (make_run("PP", pass_rate=True), "says pass_rate: True, but its results give 1.0"),
    (make_run("PP", pass_rate=None), "says pass_rate: None"),
    (make_run("PP", grading_version="1"), "written by an older version"),
    (make_run("PP", settings=[]), "'settings' is not an object"),
    (make_run("PP", usage=[]), "'usage' is not an object"),
    (make_run("PP", settings={"temperature": float("nan")}), "NaN is not a number"),
    (json.dumps(make_run("PP", settings={"temperature": 1.5})).replace("1.5", "1e999"), "1e999 is not a number"),
    (make_run("PP", usage={"latency_ms": {"p50": 1, "p95": float("nan")}}), "NaN is not a number"),
    (make_run("PP", usage={"latency_ms": {"p50": 1, "p95": -1}}), "no usable numbers for latency_ms"),
    (make_run("PP", usage={"latency_ms": {"p50": 1, "p95": 10**400}}), "no usable numbers for latency_ms"),
    (make_run("PP", settings=["seed"]), "'settings' is not an object"),
    (make_run("PP", usage=[1]), "'usage' is not an object"),
    (make_run("PP", usage={"latency_ms": {"p50": 1}}), "no usable numbers for latency_ms"),
    (make_run(""), "no results"),
    ("[]", "not a stored run"),
    ("{", "cannot read"),
    ("[" * 100_000, "cannot read"),
]


@pytest.mark.parametrize("bad,message", BAD_RUNS)
@pytest.mark.parametrize("side", ["baseline", "current"])
def test_runs_that_cannot_be_compared_exit_2_with_a_reason(tmp_path, capsys, bad, message, side):
    good = make_run("PP")
    pair = (bad, good) if side == "baseline" else (good, bad)
    assert run_gate(tmp_path, *pair, "--json") == 2
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] is False and message in result["error"]


def test_a_summary_that_cannot_be_written_exits_2(tmp_path, capsys):
    assert run_gate(tmp_path, make_run("PP"), make_run("PP"), "--markdown", str(tmp_path)) == 2
    assert "cannot write the summary" in capsys.readouterr().err


def test_a_crash_in_the_gate_does_not_read_as_a_worse_model(tmp_path, monkeypatch, capsys):
    """Python exits 1 on an unexpected error, and here 1 means "blocked"."""
    monkeypatch.setattr("evals_from_logs.gate.compare", lambda *runs: 1 / 0)
    assert run_gate(tmp_path, make_run("PP"), make_run("PP")) == 2
    assert "ZeroDivisionError" in capsys.readouterr().err


def test_a_missing_file_exits_2(tmp_path, capsys):
    assert main(["gate", "--baseline", str(tmp_path / "none.json"), "--current", str(tmp_path / "none.json")]) == 2
    assert "cannot read" in capsys.readouterr().err


@pytest.mark.parametrize("options", [[], ["--json"]])
@pytest.mark.parametrize("flags", [[], ["-u"]])
def test_output_that_nobody_reads_does_not_read_as_a_worse_model(tmp_path, flags, options):
    """A log collector that dies closes the pipe. The verdict never arrived, so this is not a 1."""
    run = write(tmp_path / "a.json", make_run("PP"))
    reader, writer = os.pipe()
    os.close(reader)
    try:
        done = subprocess.run(
            [sys.executable, *flags, "-m", "evals_from_logs", "gate", "--baseline", run, "--current", run, *options],
            cwd=ROOT, stdout=writer, stderr=subprocess.PIPE, text=True, timeout=120,
        )
    finally:
        os.close(writer)
    assert done.returncode == 2, done.stderr
    assert "Error" in done.stderr
