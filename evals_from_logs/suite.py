"""Stage 6 and 7: write a runnable suite from the drafts, and run a suite on a model."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

from .errors import InputError, ModelError
from .models import Model
from .rubrics import ANY_BEHAVIOUR, DRAFT_STATUS, behaviour_for_prompt, grade, must_mention_for

BEHAVIOURS = {"answer", "refuse", "ask_for_details", "escalate", ANY_BEHAVIOUR}


def write_suite(cluster_artifact: dict, sample_artifact: dict, rubric_artifact: dict, name: str) -> dict:
    """Join representatives and rubrics into one suite. Traffic is split evenly over
    a cluster's tests, so the weights of all tests sum to 1."""
    traffic = {c["cluster_id"]: c["traffic_share"] for c in cluster_artifact["clusters"]}
    rubrics = {c["cluster_id"]: c["rubric"] for c in rubric_artifact["clusters"]}
    tests = []
    for item in sample_artifact["clusters"]:
        cluster_id = item["cluster_id"]
        rubric = rubrics[cluster_id]
        for number, rep in enumerate(item["representatives"], 1):
            test_rubric = {k: v for k, v in rubric.items() if k not in {"candidate_terms", "term_support"}}
            test_rubric["required_behaviour"] = behaviour_for_prompt(rubric, rep["prompt"])
            test_rubric["must_mention"] = (
                {"terms": [], "min_match": 0}
                if test_rubric["required_behaviour"] == "refuse"
                else must_mention_for(rubric, rep["prompt"])
            )
            tests.append({
                "id": f"{cluster_id}-t{number}",
                "cluster_id": cluster_id,
                "source_record_id": rep["record_id"],
                "role": rep["role"],
                "prompt": rep["prompt"],
                "weight": round(traffic[cluster_id] / len(item["representatives"]), 6),
                "rubric": test_rubric,
            })
    return {
        "schema_version": 1,
        "suite": name,
        "status": DRAFT_STATUS,
        "note": "Mined automatically. Every rubric is a draft. Read and correct them before trusting a score.",
        "tests": tests,
    }


def count_non_refusal_tests_without_terms(tests: list[dict]) -> int:
    """Count drafts with no content requirement, excluding deliberate refusals."""
    return sum(
        not test["rubric"]["must_mention"]["terms"] and test["rubric"]["required_behaviour"] != "refuse"
        for test in tests
    )


def validate_suite(suite: object) -> dict:
    """Check a suite's shape, so a bad file fails with a useful message."""
    if not isinstance(suite, dict) or not isinstance(suite.get("tests"), list):
        raise InputError("suite must be a JSON object with a 'tests' list")
    if suite.get("schema_version") != 1:
        raise InputError(f"unsupported suite schema_version: {suite.get('schema_version')!r} (expected 1)")
    if not suite["tests"]:
        raise InputError("suite has no tests")
    for index, test in enumerate(suite["tests"]):
        where = f"test {index} ({test.get('id', 'no id') if isinstance(test, dict) else 'not an object'})"
        if not isinstance(test, dict) or not isinstance(test.get("prompt"), str) or not isinstance(test.get("id"), str):
            raise InputError(f"{where}: needs string 'id' and 'prompt'")
        if "weight" in test:
            weight = test["weight"]
            try:
                # A JSON integer can be too large for a float, so convert before checking.
                as_float = float(weight) if type(weight) in (int, float) else math.nan
            except OverflowError:
                as_float = math.inf
            if not math.isfinite(as_float) or as_float < 0:
                raise InputError(f"{where}: 'weight' must be a finite number, zero or more")
        rubric = test.get("rubric")
        if not isinstance(rubric, dict) or not isinstance(rubric.get("required_behaviour"), str) or rubric["required_behaviour"] not in BEHAVIOURS:
            raise InputError(f"{where}: rubric.required_behaviour must be one of {sorted(BEHAVIOURS)}")
        must = rubric.get("must_mention", {"terms": [], "min_match": 0})
        if not isinstance(must, dict) or not isinstance(must.get("terms"), list) or type(must.get("min_match")) is not int:
            raise InputError(f"{where}: rubric.must_mention needs 'terms' and integer 'min_match'")
        if any(not isinstance(term, str) for term in must["terms"]) or not 0 <= must["min_match"] <= len(must["terms"]):
            raise InputError(f"{where}: rubric.must_mention needs string terms and a feasible min_match")
        if any(not term.strip() for term in must["terms"]):
            # A blank term is found in every reply, so it would award content credit for nothing.
            raise InputError(f"{where}: rubric.must_mention has a blank term")
        patterns = rubric.get("forbidden_patterns", [])
        if not isinstance(patterns, list):
            raise InputError(f"{where}: rubric.forbidden_patterns must be a list")
        for item in patterns:
            if not isinstance(item, dict) or not isinstance(item.get("pattern"), str) or not isinstance(item.get("why"), str):
                raise InputError(f"{where}: bad forbidden pattern: needs string 'pattern' and 'why'")
            try:
                re.compile(item["pattern"])
            except (re.error, KeyError, TypeError) as exc:
                raise InputError(f"{where}: bad forbidden pattern: {exc}") from None
    return suite


def load_suite(path: Path | str) -> dict:
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise InputError(f"cannot read suite file {path}: {exc.strerror or exc}") from None
    except UnicodeDecodeError as exc:
        raise InputError(f"suite file {path} is not UTF-8: {exc}") from None
    try:
        return validate_suite(json.loads(text))
    except json.JSONDecodeError as exc:
        raise InputError(f"suite file {path} is not valid JSON: {exc}") from None


def run_suite(suite: dict, model: Model) -> dict:
    """Run every test through the model and grade it. Weights default to equal."""
    validate_suite(suite)
    results = []
    failures: Counter[str] = Counter()
    errors = 0
    total_weight = 0.0
    passed_weight = 0.0
    default_weight = 1.0 / len(suite["tests"])
    runnable = [test for test in suite["tests"] if test.get("review_status") != "reject"]
    skipped = len(suite["tests"]) - len(runnable)
    weights = [float(test.get("weight", default_weight)) for test in runnable]
    # Plain sums give the reported rate. Only when they would overflow are weights divided by
    # the largest one first, which keeps the sums finite (the rate can then differ in the last digit).
    scale = 1.0 if math.isfinite(sum(weights)) else max(weights)
    for test, raw_weight in zip(runnable, weights):
        weight = raw_weight / scale
        total_weight += weight
        try:
            response = model.complete(test["prompt"])
        except ModelError as exc:
            errors += 1
            failures["model_error"] += 1
            results.append({"id": test["id"], "passed": False, "error": str(exc), "checks": []})
            continue
        verdict = grade(test["rubric"], response)
        if verdict["passed"]:
            passed_weight += weight
        for check in verdict["checks"]:
            if not check["passed"]:
                failures[check["check"]] += 1
        results.append({"id": test["id"], "response": response, **verdict})
    if not results:
        raise InputError("no runnable tests remain after review")
    n_passed = sum(1 for r in results if r["passed"])
    return {
        "suite": suite.get("suite", "unnamed"),
        "suite_status": suite.get("status", ""),
        "model": model.name,
        "tests": len(results),
        # Rejecting a failing test raises the pass rate, so the run says how many were left out.
        "skipped_rejected": skipped,
        "passed": n_passed,
        "errors": errors,
        "pass_rate": round(n_passed / len(results), 4),
        "traffic_weighted_pass_rate": round(passed_weight / total_weight, 4) if total_weight else 0.0,
        "failed_checks": dict(sorted(failures.items())),
        "results": results,
    }
