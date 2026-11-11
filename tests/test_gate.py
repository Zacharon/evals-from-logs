"""Regression gates reject incompatible or invalid evidence, in both CLI views."""

import json
from pathlib import Path

import pytest

from evals_from_logs.cli import main


def write_run(path: Path, rate: float = 1.0, **changes) -> Path:
    run = {"suite": "test", "tests": 1, "results": [{"id": "one"}], "pass_rate": rate}
    run.update(changes)
    path.write_text(json.dumps(run), encoding="utf-8")
    return path


@pytest.mark.parametrize("as_json", [False, True])
@pytest.mark.parametrize("baseline,current,exit_code", [(1.0, 0.0, 1), (0.5, 0.5, 0), (0.0, 1.0, 0)])
def test_gate_lower_equal_and_improved_rates(tmp_path, capsys, as_json, baseline, current, exit_code):
    base = write_run(tmp_path / "base.json", baseline)
    now = write_run(tmp_path / "now.json", current)
    args = ["gate", "--baseline", str(base), "--current", str(now)]
    if as_json:
        args.append("--json")
    assert main(args) == exit_code
    output = capsys.readouterr().out
    if as_json:
        assert json.loads(output) == {"ok": exit_code == 0, "baseline": baseline, "current": current}
    else:
        assert f"Gate {'PASS' if exit_code == 0 else 'FAIL'}" in output
        assert f"baseline {baseline * 100:.1f}%, current {current * 100:.1f}%" in output


@pytest.mark.parametrize("changes", [{"suite": "other"}, {"results": [{"id": "other"}]}])
def test_gate_rejects_mismatched_identity(tmp_path, capsys, changes):
    base = write_run(tmp_path / "base.json")
    now = write_run(tmp_path / "now.json", **changes)
    assert main(["gate", "--baseline", str(base), "--current", str(now)]) == 1
    assert "suite/test identities differ" in capsys.readouterr().err


@pytest.mark.parametrize("content", [None, "{", "[]", '{"pass_rate": 0}',
    '{"suite":"test","tests":1,"results":[null],"pass_rate":0}'])
@pytest.mark.parametrize("side", ["baseline", "current"])
def test_gate_refuses_missing_or_malformed_file(tmp_path, capsys, content, side):
    good = write_run(tmp_path / "good.json")
    bad = tmp_path / "bad.json"
    if content is not None:
        bad.write_text(content, encoding="utf-8")
    base, now = (bad, good) if side == "baseline" else (good, bad)
    assert main(["gate", "--baseline", str(base), "--current", str(now), "--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] is False
    assert result["error"]


@pytest.mark.parametrize("changes", [
    {"tests": 0, "results": []}, {"results": []}, {"tests": 2},
    {"pass_rate": -0.1}, {"pass_rate": 1.1}, {"pass_rate": float("nan")},
    {"pass_rate": float("inf")}, {"pass_rate": True},
    {"pass_rate": 10 ** 400},
])
def test_gate_refuses_empty_or_invalid_run(tmp_path, capsys, changes):
    base = write_run(tmp_path / "base.json")
    now = write_run(tmp_path / "now.json", **changes)
    assert main(["gate", "--baseline", str(base), "--current", str(now)]) == 1
    assert "error:" in capsys.readouterr().err
