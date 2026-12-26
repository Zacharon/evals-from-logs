"""The installed tool is the same program as `python -m evals_from_logs`."""

import importlib
import tomllib
from pathlib import Path

import evals_from_logs

ROOT = Path(__file__).resolve().parent.parent
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_the_console_command_runs_the_same_main(capsys):
    module, _, function = PROJECT["project"]["scripts"]["evals-from-logs"].partition(":")
    main = getattr(importlib.import_module(module), function)
    assert main is importlib.import_module("evals_from_logs.cli").main
    assert main(["mine", "--input", "no-such-file.jsonl"]) == 1  # the command returns this as its exit code
    assert "not found" in capsys.readouterr().err


def test_every_module_is_inside_the_one_listed_package():
    assert PROJECT["tool"]["setuptools"]["packages"] == ["evals_from_logs"]
    assert [path for path in Path(evals_from_logs.__file__).parent.rglob("*.py") if path.parent.name != "evals_from_logs"] == []


def test_the_tested_scikit_learn_is_the_lowest_one_allowed():
    pins = dict(line.split("==") for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").split())
    assert f"scikit-learn>={pins['scikit-learn']},<2" in PROJECT["project"]["dependencies"]
