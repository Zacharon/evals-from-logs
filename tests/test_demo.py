"""Exercise the demo entry point with an explicit synthetic output directory."""

import json
from pathlib import Path

import demo
from evals_from_logs.cli import main


def test_synthetic_demo_writes_an_isolated_report(tmp_path, monkeypatch, capsys):
    def unexpected(*args):
        raise AssertionError("the synthetic demo entered the combined report path")

    monkeypatch.setattr(demo, "sibling", unexpected)
    monkeypatch.setattr(demo, "update_readme", unexpected)
    out = tmp_path / "synthetic"
    cwd = Path.cwd()

    assert demo.main(["--synthetic-out", str(out)]) == 0
    assert Path.cwd() == cwd
    assert "Negative controls passed." in capsys.readouterr().out
    reports = out / "reports"
    assert not (reports / "sibling").exists()
    assert not (reports / "public").exists()
    assert (out / "data" / "synthetic_logs.jsonl").is_file()
    assert (reports / "synthetic" / "06_suite.json").is_file()
    report = (reports / "synthetic_report.md").read_text(encoding="utf-8")
    assert "**SYNTHETIC data.**" in report
    assert main(["report", "--dir", str(reports), "--json"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert set(summary) == {"synthetic"}
    assert summary["synthetic"]["data"] == "SYNTHETIC"
    assert summary["synthetic"]["records"] == 204
