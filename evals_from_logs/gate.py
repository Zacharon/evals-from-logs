"""Compare stored runs of the same suite and fail on a lower pass rate."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from .errors import InputError


def load_run(path: Path) -> dict:
    """Refuse missing, malformed or empty runs before comparing their rates."""
    try:
        run = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InputError(f"cannot read run {path}: {exc}") from None
    if not isinstance(run, dict):
        raise InputError(f"{path}: run must be a JSON object")
    rate = run.get("pass_rate")
    if type(rate) not in (int, float) or not 0 <= rate <= 1 or not math.isfinite(rate):
        raise InputError(f"{path}: invalid pass_rate; expected a finite number from 0 to 1")
    count = run.get("tests")
    results = run.get("results")
    if type(count) is not int or count <= 0 or not isinstance(results, list) or not results:
        raise InputError(f"{path}: empty or invalid run")
    if len(results) != count:
        raise InputError(f"{path}: tests count does not match results")
    if not isinstance(run.get("suite"), str):
        raise InputError(f"{path}: run needs a string suite name")
    if any(not isinstance(row, dict) or not isinstance(row.get("id"), str) for row in results):
        raise InputError(f"{path}: each result needs a string test id")
    return run


def gate(args: argparse.Namespace) -> dict:
    """Compare rates with identical suite names and ordered test identities.

    This does not fingerprint prompts or rubrics. Keep the suite fixed.
    """
    baseline = load_run(Path(args.baseline))
    current = load_run(Path(args.current))
    baseline_ids = [row["id"] for row in baseline["results"]]
    current_ids = [row["id"] for row in current["results"]]
    if baseline["suite"] != current["suite"] or baseline_ids != current_ids:
        raise InputError("suite/test identities differ")
    return {
        "ok": current["pass_rate"] >= baseline["pass_rate"],
        "baseline": baseline["pass_rate"],
        "current": current["pass_rate"],
    }
