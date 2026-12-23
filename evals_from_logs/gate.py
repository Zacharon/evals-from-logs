"""Compare two stored runs of the same tests and decide whether to block a change.

The rule, and why, is in docs/GATE.md. In short: block when more tests broke than chance
explains, or when any must-pass test newly fails.
"""

from __future__ import annotations

import argparse
import json
import math
import random
from pathlib import Path

from .errors import InputError
from .reporting import gate_markdown
from .runs import refuse_input_as_output

ALPHA = 0.05
RESAMPLES = 10_000
BOOTSTRAP_SEED = 0
# With fewer changed tests than this, even a clean sweep in one direction has p >= ALPHA.
MIN_CHANGED = next(n for n in range(1, 100) if 2 * 0.5**n < ALPHA)  # 6
# No run takes this many milliseconds or tokens. A larger number is damage.
MAX_STATISTIC = 1e15


def _no_repeated_keys(pairs: list[tuple[str, object]]) -> dict:
    """JSON readers keep the last of two equal keys, so a second "passed" would win unseen."""
    found = dict(pairs)
    if len(found) != len(pairs):
        repeated = next(key for i, (key, _) in enumerate(pairs) if key in dict(pairs[:i]))
        raise ValueError(f"'{repeated}' appears twice in one object")
    return found


def _real_number(text: str) -> float:
    """Python reads NaN and 1e999, but no other JSON reader has to accept what the gate then prints."""
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"{text} is not a number a run can hold")
    return value


def load_run(path: Path) -> dict:
    """Read a stored run, and refuse one that cannot support a comparison."""
    try:
        run = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_no_repeated_keys, parse_float=_real_number, parse_constant=_real_number,
        )
    except (OSError, ValueError, RecursionError) as exc:
        raise InputError(f"cannot read run {path}: {exc}") from None
    rows = run.get("results") if isinstance(run, dict) else None
    if not isinstance(rows, list) or not rows:
        raise InputError(f"{path}: not a stored run, or a run with no results")
    if any(not isinstance(row, dict) or not isinstance(row.get("id"), str) for row in rows):
        raise InputError(f"{path}: each result needs a string test id")
    if len({row["id"] for row in rows}) != len(rows):
        raise InputError(f"{path}: a test id appears twice")
    if not isinstance(run.get("suite_fingerprint"), str) or type(run.get("grading_version")) is not int:
        raise InputError(
            f"{path}: this run does not say which suite content or grading version it used, so it may not be "
            "comparable. It was written by an older version. Run the suite again to get a file the gate can use."
        )
    errors = sum(1 for row in rows if "error" in row)
    if errors:
        raise InputError(
            f"{path}: {errors} of {len(rows)} tests have a model error, so this run is not finished. "
            "Repeat the run command with --resume to ask only those tests again."
        )
    if any(type(row.get("passed")) is not bool for row in rows):
        raise InputError(f"{path}: each result needs a true or false 'passed'")
    _check_adds_up(path, run)
    _check_extras(path, run)
    return run


def _check_adds_up(path: Path, run: dict) -> None:
    """A file that was cut short, merged or edited by hand rarely agrees with itself."""
    rows = run["results"]
    for row in rows:
        checks = row.get("checks")
        if (
            not isinstance(checks, list) or not checks
            or any(not isinstance(check, dict) or type(check.get("passed")) is not bool for check in checks)
            or row["passed"] != all(check["passed"] for check in checks)
        ):
            raise InputError(f"{path}: {row['id']}: 'passed' does not match its own checks, so the file was changed or damaged")
        if any(not isinstance(check.get("check"), str) for check in checks):
            raise InputError(f"{path}: {row['id']}: a check has no name, so the file was changed or damaged")
    declared = {key: (run.get(key), found) for key, found in (
        ("tests", len(rows)), ("passed", sum(row["passed"] for row in rows)), ("errors", 0),
    )}
    if "sample" in run:
        declared["sample"] = (run["sample"].get("tests") if isinstance(run["sample"], dict) else None, len(rows))
    for key, (said, found) in declared.items():
        if type(said) is not int or said != found:
            raise InputError(f"{path}: the file says {key}: {said}, but its results give {found}, so it was changed or damaged")
    rate = round(declared["passed"][1] / len(rows), 4)
    said = run.get("pass_rate", rate)
    if type(said) not in {int, float} or said != rate:  # True == 1 in Python
        raise InputError(f"{path}: the file says pass_rate: {said}, but its results give {rate}, so it was changed or damaged")


def _check_extras(path: Path, run: dict) -> None:
    """Settings, times and tokens never decide the verdict, but the report prints them."""
    for key in ("settings", "usage"):
        if not isinstance(run.get(key, {}), dict):
            raise InputError(f"{path}: '{key}' is not an object, so the file was changed or damaged")
    usage = run.get("usage") or {}
    for key, stats in (("latency_ms", ("p50", "p95")), ("output_tokens", ("p50", "total")), ("prompt_tokens", ("total",))):
        if key in usage and not (
            isinstance(usage[key], dict)
            and all(type(usage[key].get(stat)) in {int, float} and 0 <= usage[key][stat] < MAX_STATISTIC for stat in stats)
        ):
            raise InputError(f"{path}: 'usage' has no usable numbers for {key}, so the file was changed or damaged")


def load_must_pass(path: Path, known: set[str]) -> list[str]:
    """Test ids, one per line. '#' starts a comment. An unknown id is an error, because a
    typo here would silently protect nothing."""
    try:
        lines = path.read_text(encoding="utf-8").split("\n")
    except (OSError, ValueError) as exc:
        raise InputError(f"cannot read must-pass list {path}: {exc}") from None
    ids = [text for line in lines if (text := line.split("#", 1)[0].strip())]
    if not ids:
        raise InputError(f"{path}: the must-pass list names no test, so it would protect nothing. Add ids or drop --must-pass.")
    unknown = [test_id for test_id in ids if test_id not in known]
    if unknown:
        raise InputError(f"{path}: not in these runs: {', '.join(unknown)}. Held-back and rejected tests are never run.")
    return ids


def mcnemar_p(broke: int, fixed: int) -> float:
    """Exact two-sided McNemar test. If a change does nothing, each test whose verdict
    changed was as likely to break as to be fixed: a fair coin. This is the chance of a
    split at least this uneven."""
    changed = broke + fixed
    tail = sum(math.comb(changed, k) for k in range(min(broke, fixed) + 1))
    return min(1.0, 2 * tail / 2**changed)


def bootstrap_interval(differences: list[int]) -> list[float]:
    """95% interval for the change in pass rate: resample tests, keeping each test's two
    verdicts together. The seed is fixed, so the same files give the same interval."""
    draw = random.Random(BOOTSTRAP_SEED)
    size = len(differences)
    means = sorted(sum(draw.choices(differences, k=size)) / size for _ in range(RESAMPLES))
    return [round(means[int(RESAMPLES * 0.025)], 4), round(means[int(RESAMPLES * 0.975) - 1], 4)]


def decide(broke: int, fixed: int) -> tuple[str, str]:
    """The verdict and a plain reason for it."""
    changed = broke + fixed
    if not changed:
        return "no clear difference", "every test gave the same verdict in both runs"
    if changed < MIN_CHANGED:
        return "can't tell", (
            f"only {changed} test{'s' if changed > 1 else ''} changed. With fewer than {MIN_CHANGED}, chance alone "
            "could explain even a change that all goes one way"
        )
    if mcnemar_p(broke, fixed) >= ALPHA:
        return "no clear difference", f"tests broken: {broke}, tests fixed: {fixed}, a split chance could easily give"
    return ("worse" if broke > fixed else "better"), f"tests broken: {broke}, tests fixed: {fixed}, more uneven than chance explains"


def _side(run: dict) -> dict:
    passed = sum(1 for row in run["results"] if row["passed"])
    total = len(run["results"])
    return {
        "model": run.get("model"), "passed": passed, "tests": total, "pass_rate": round(passed / total, 4),
        "usage": run.get("usage") or {},
    }


def compare(baseline: dict, current: dict, must_pass: list[str] | None = None) -> dict:
    """Pair the two runs test by test. Raises InputError when they are not comparable."""
    if baseline["suite_fingerprint"] != current["suite_fingerprint"]:
        raise InputError(
            "the two runs used different tests: a prompt or rubric was added, removed or changed. "
            "A score from one says nothing about the other. Run the old model on the new suite to get a new baseline."
        )
    if baseline["grading_version"] != current["grading_version"]:
        raise InputError(
            f"the two runs were graded by different versions of the grader ({baseline['grading_version']} and "
            f"{current['grading_version']}), so a verdict can change with no change in the model. Run the baseline again."
        )
    before = {row["id"]: row for row in baseline["results"]}
    after = {row["id"]: row for row in current["results"]}
    if before.keys() != after.keys():
        raise InputError("the two runs do not hold results for the same tests")

    broke = [test_id for test_id in before if before[test_id]["passed"] and not after[test_id]["passed"]]
    fixed = [test_id for test_id in before if after[test_id]["passed"] and not before[test_id]["passed"]]
    differences = [after[test_id]["passed"] - before[test_id]["passed"] for test_id in before]
    verdict, reason = decide(len(broke), len(fixed))
    critical = must_pass or []
    critical_broke = [test_id for test_id in critical if test_id in set(broke)]
    blocked_by = []
    if verdict == "worse":
        blocked_by.append("the new run is worse")
    if critical_broke:
        blocked_by.append(f"must-pass tests newly fail: {', '.join(critical_broke)}")
    old, new = baseline.get("settings") or {}, current.get("settings") or {}
    return {
        "ok": not blocked_by,
        "verdict": verdict,
        "reason": reason,
        "blocked_by": blocked_by,
        "baseline": _side(baseline),
        "current": _side(current),
        "settings_changed": {
            key: [old.get(key), new.get(key)] for key in sorted({*old, *new}) if old.get(key) != new.get(key)
        },
        "difference": round(sum(differences) / len(differences), 4),
        "difference_95": bootstrap_interval(differences),
        "p_value": float(f"{mcnemar_p(len(broke), len(fixed)):.4g}"),
        "newly_failing": [
            {"id": test_id, "failed_checks": [c["check"] for c in after[test_id].get("checks", []) if not c["passed"]]}
            for test_id in broke
        ],
        "newly_passing": fixed,
        "unchanged": {
            "passing": sum(1 for test_id in before if before[test_id]["passed"] and after[test_id]["passed"]),
            "failing": sum(1 for test_id in before if not before[test_id]["passed"] and not after[test_id]["passed"]),
        },
        "must_pass": {
            "tests": len(critical), "newly_failing": critical_broke,
            "failing_in_both": [t for t in critical if not before[t]["passed"] and not after[t]["passed"]],
        },
    }


def gate(args: argparse.Namespace) -> dict:
    refuse_input_as_output("--markdown", args.markdown, [args.baseline, args.current, args.must_pass])
    try:
        baseline, current = load_run(Path(args.baseline)), load_run(Path(args.current))
        must_pass = None
        if args.must_pass is not None:
            if not args.must_pass.strip():  # often an unset variable in a CI script
                raise InputError("--must-pass is empty, so it would protect nothing. Name a file or drop the option.")
            must_pass = load_must_pass(Path(args.must_pass), {row["id"] for row in baseline["results"]})
        result = compare(baseline, current, must_pass)
    except InputError as exc:
        _append(args.markdown, f"## Eval gate: CANNOT COMPARE\n\n{exc}\n")
        raise
    _append(args.markdown, gate_markdown(result))
    return result


def _append(path: str | None, text: str) -> None:
    """Append, because that is how a CI job summary file is meant to be written."""
    if path:
        try:
            with Path(path).open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        except OSError as exc:
            raise InputError(f"cannot write the summary to {path}: {exc}") from None
