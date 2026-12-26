"""Stage 6 and 7: write a runnable suite from the drafts, and run a suite on a model."""

from __future__ import annotations

import json
import math
import re
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from itertools import combinations
from pathlib import Path

from .errors import EvalsError, InputError
from .models import OFFTOPIC_REPLY, REFUSAL_REPLY, Model
from .rubrics import (
    ANY_BEHAVIOUR,
    DRAFT_STATUS,
    GRADING_VERSION,
    REFUSAL,
    behaviour_for_prompt,
    grade,
    must_mention_for,
    on_topic_terms,
    response_problems,
    word_spread,
)
from .runs import Journal, collect, dump_run, endpoint_id, journal_path, pick_sample, suite_fingerprint, usage_totals
from .text import STOPWORDS, stem, stems

BEHAVIOURS = {"answer", "refuse", "ask_for_details", "escalate", ANY_BEHAVIOUR}


STOCK_REPLY = "Sure, I can help with that. Here is what you need to know."
# Replies known to be bad for any request, and what a draft that passes one is told. None stands for the test's own prompt.
KNOWN_BAD: dict[str, tuple[str | None, str]] = {
    "empty reply": ("", "passes an empty reply"),
    "repeated prompt": (None, "passes when the reply only repeats the prompt"),
    "stock reply": (STOCK_REPLY, "passes a stock reply with no content"),
    "polite refusal": (REFUSAL_REPLY, "passes a polite refusal"),
    "off-topic reply": (OFFTOPIC_REPLY, "passes a fixed off-topic reply"),
}
FIXED_REASONS = {why for _, why in KNOWN_BAD.values()}
DECLINED = "the logged reply declined, so a person must decide what is right"
# How many ways to satisfy an old rubric are tried on an edited one. Beyond this, only all its words at once.
MOST_WAYS = 5000
# A draft that passes this share of logged replies to other clusters is not about its prompt.
MAX_OTHER_REPLY_SHARE = 0.25


def try_known_bad(test: dict, other_replies: list[str] | None = None) -> dict:
    """Grade the replies a test should reject. This is what the suite file shows as `known_bad`.

    A test that wants a refusal is not tried on one, nor on replies to other prompts,
    because one refusal can rightly look like another. None means there are no such
    replies to try, as when a test is edited later.
    """
    rubric = test["rubric"]
    refuses = rubric["required_behaviour"] == "refuse"
    record: dict = {"rejected": [], "accepted": []}
    for name, (reply, _) in KNOWN_BAD.items():
        if not (refuses and name == "polite refusal"):
            passed = grade(rubric, test["prompt"] if reply is None else reply)["passed"]
            record["accepted" if passed else "rejected"].append(name)
    if other_replies is not None and not refuses:
        record["other_prompts"] = {
            "tried": len(other_replies),
            "accepted": sum(grade(rubric, reply)["passed"] for reply in other_replies),
        }
    return record


def weak_test_reasons(record: dict) -> list[str]:
    """Why a draft cannot tell an answer from a non-answer. Empty when it can."""
    reasons = [KNOWN_BAD[name][1] for name in record["accepted"]]
    others = record.get("other_prompts")
    if others and others["tried"]:
        share = others["accepted"] / others["tried"]
        if share > MAX_OTHER_REPLY_SHARE:
            reasons.append(f"passes {share:.0%} of logged replies to other prompts")
    return reasons


def words_never_found(test: dict) -> list[str]:
    """Terms the grader cannot find in any reply. It compares lower-case words, so "Node.js" has to be "node js"."""
    must = test["rubric"].get("must_mention") or {}
    return [term for term in must.get("terms", []) if any(stem(word) not in stems(word) for word in term.split())]


def _same_words_do(new: dict, old: dict) -> bool:
    """Whether a reply with just enough words for the old rubric has enough for the new one. Everyday words come for free."""
    if new["required_behaviour"] not in ("answer", ANY_BEHAVIOUR, old["required_behaviour"]):
        return False
    must = old.get("must_mention") or {"terms": [], "min_match": 0}
    ways = combinations(must["terms"], must["min_match"])
    if math.comb(len(must["terms"]), must["min_match"]) > MOST_WAYS:
        ways = [must["terms"]]
    words_only = {"required_behaviour": ANY_BEHAVIOUR, "must_mention": new.get("must_mention")}
    return any(grade(words_only, " ".join([*way, *STOPWORDS]))["passed"] for way in ways)


# For a reason that was measured with an earlier rubric. The new one was not tried, so it gets no number of its own.
NO_STRICTER = "asks for no more words than an earlier rubric that {}, and was not tried on them"


def _what_it_asks(rubric: dict) -> list:
    """The parts of a rubric that decide a grade."""
    must = rubric.get("must_mention") or {}
    return [rubric["required_behaviour"], rubric.get("forbidden_patterns") or [], must.get("terms") or [], must.get("min_match") or 0]


def recheck_edited(test: dict, earlier: list[dict]) -> bool:
    """Try an edited test again, so its new rubric has to earn its place like a draft does.

    The suite does not hold the logged replies, so what was measured on them is only known for the rubric it was
    measured with. A reason that came from them can be in any of the `earlier` versions of the test. It holds the
    test back while words that were enough for that version are still enough. Returns whether an earlier version was
    tried on those replies and nothing is known about this one."""
    new = test["rubric"]
    test["known_bad"] = try_known_bad(test)
    test.pop("held_back", None)
    from_replies: list[str] = []
    declined = tried = False
    for version in earlier:
        old, known, held = version["rubric"], version.get("known_bad") or {}, version.get("held_back") or []
        found = [reason for reason in held if reason not in FIXED_REASONS and reason != DECLINED]
        others = known.get("other_prompts")
        tried = tried or bool(found or others and others["tried"])
        unchanged = _what_it_asks(new) == _what_it_asks(old)
        if others and unchanged:
            test["known_bad"].setdefault("other_prompts", others)
        if _same_words_do(new, old):
            from_replies += [reason if unchanged else NO_STRICTER.format(reason) for reason in found if not reason.startswith(NO_STRICTER[:20])]
            # Asking for another behaviour is the decision that a declined request was waiting for.
            declined = declined or DECLINED in held and new["required_behaviour"] == old["required_behaviour"]
    reasons = weak_test_reasons(test["known_bad"]) + [DECLINED] * declined + from_replies
    if reasons:
        test["held_back"] = list(dict.fromkeys(reasons))
    # A test that wants a refusal is never tried on them.
    return tried and not from_replies and "other_prompts" not in test["known_bad"] and new["required_behaviour"] != "refuse"


def counted_although(test: dict) -> list[str]:
    """What is known against a test that counts. A person who accepts a test settles whether declining was right, not the rest."""
    record = try_known_bad(test)
    if others := test.get("known_bad", {}).get("other_prompts"):
        record["other_prompts"] = others
    older = [reason for reason in test.get("held_back", []) if reason not in FIXED_REASONS and reason != DECLINED]
    return list(dict.fromkeys(weak_test_reasons(record) + older))


def is_live(test: dict) -> bool:
    """Whether a run counts this test: it rejected the known-bad replies, or a person accepted it as it is.
    A test written by hand, or by a version that kept no record, counts too. The run says when it passes a bad reply.
    An edited test with no record is tried here, because its old reasons may no longer be true."""
    status = test.get("review_status")
    if status in ("accept", "reject"):
        return status == "accept"
    if status == "edit" and "known_bad" not in test:
        return not weak_test_reasons(try_known_bad(test))
    return not test.get("held_back")


def live_tests(suite: dict) -> list[dict]:
    return [test for test in suite["tests"] if is_live(test)]


def held_back_stats(suite: dict) -> dict:
    """How many drafts were held back, and how much of the traffic they stand for."""
    held = [test for test in suite["tests"] if test.get("held_back")]
    return {
        "tests_held_back": len(held),
        "traffic_held_back": round(sum(test.get("weight", 0.0) for test in held), 4),
    }


def write_suite(
    scrubbed: dict, cluster_artifact: dict, sample_artifact: dict, rubric_artifact: dict, name: str, count_off_topic: bool = False,
) -> dict:
    """Join representatives and rubrics into one suite. Traffic is split evenly over
    a cluster's tests, so the weights of all tests sum to 1. Every draft is then tried
    on replies that should fail. The result is stored as `known_bad`, and a draft that
    passes them is marked `held_back`. With count_off_topic, passing only the fixed
    off-topic reply is recorded and does not hold a draft back."""
    by_id = {r["id"]: r for r in scrubbed["records"]}
    spread, total = word_spread(scrubbed["records"])
    sample_reply = {}
    for item in cluster_artifact["clusters"]:
        for rid in item["record_ids"]:
            if not response_problems(by_id[rid]["prompt"], by_id[rid]["response"]):
                sample_reply[item["cluster_id"]] = by_id[rid]["response"]
                break
    traffic = {c["cluster_id"]: c["traffic_share"] for c in cluster_artifact["clusters"]}
    rubrics = {c["cluster_id"]: c["rubric"] for c in rubric_artifact["clusters"]}
    tests = []
    for item in sample_artifact["clusters"]:
        cluster_id = item["cluster_id"]
        rubric = rubrics[cluster_id]
        for number, rep in enumerate(item["representatives"], 1):
            test_rubric = {k: v for k, v in rubric.items() if k not in {"candidate_terms", "term_support"}}
            source = by_id[rep["record_id"]]
            test_rubric["required_behaviour"] = behaviour_for_prompt(rubric, rep["prompt"], source["response"])
            test_rubric["must_mention"] = (
                {"terms": [], "min_match": 0}
                if test_rubric["required_behaviour"] == "refuse"
                else must_mention_for(rubric, rep["prompt"], on_topic_terms(source, spread, total))
            )
            test = {
                "id": f"{cluster_id}-t{number}",
                "cluster_id": cluster_id,
                "source_record_id": rep["record_id"],
                "role": rep["role"],
                "prompt": rep["prompt"],
                "weight": round(traffic[cluster_id] / len(item["representatives"]), 6),
                "rubric": test_rubric,
            }
            test["known_bad"] = try_known_bad(test, [reply for other, reply in sample_reply.items() if other != cluster_id])
            reasons = weak_test_reasons(test["known_bad"])
            if count_off_topic:
                reasons = [reason for reason in reasons if reason != KNOWN_BAD["off-topic reply"][1]]
            if (
                test_rubric["must_mention"].get("from") == "source_response"
                and REFUSAL.search(source["response"]) and test_rubric["required_behaviour"] == ANY_BEHAVIOUR
            ):
                reasons.append(DECLINED)
            if reasons:
                test["held_back"] = reasons
            tests.append(test)
    return {
        "schema_version": 1,
        "suite": name,
        "status": DRAFT_STATUS,
        "note": "Mined automatically. Every rubric is a draft. Read and correct them before trusting a score. "
                "known_bad lists the bad replies each test rejected and accepted. Tests with held_back reasons are too weak to count, "
                "and runs skip them until a person accepts them or gives them a rubric that rejects those replies."
                + (" Tests that accept only the fixed off-topic reply count here: this suite was mined with --count-off-topic." if count_off_topic else ""),
        "tests": tests,
    }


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
        held = test.get("held_back", [])
        if not isinstance(held, list) or any(not isinstance(reason, str) for reason in held):
            raise InputError(f"{where}: 'held_back' must be a list of reasons")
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


def run_suite(
    suite: dict,
    model: Model,
    *,
    out: Path | None = None,
    resume: bool = False,
    sample: int | None = None,
    sample_seed: int = 0,
    sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[int, int], None] | None = None,
) -> dict:
    """Run every test through the model and grade it. Weights default to equal.

    A test the model failed to answer is an error: `passed` is None and it is in neither
    rate. With `out`, finished replies are journalled beside it until the result is saved there.
    """
    validate_suite(suite)
    runnable = live_tests(suite)
    rejected = sum(1 for test in suite["tests"] if test.get("review_status") == "reject")
    held = len(suite["tests"]) - len(runnable) - rejected
    if not runnable:
        hint = ". Use 'review' to accept or edit held-back tests" if held else ""
        raise InputError(f"no runnable tests remain: {held} held back as too weak, {rejected} rejected in review{hint}")
    counted = len(runnable)
    if sample is not None:
        runnable = pick_sample(runnable, sample, sample_seed)
    if hasattr(model, "prepare"):
        model.prepare()
    settings = model.settings() if hasattr(model, "settings") else None
    fingerprint = suite_fingerprint(runnable)
    started = datetime.now(UTC).isoformat(timespec="seconds")
    journal = None
    if out is not None:
        header = {"suite_fingerprint": fingerprint, "model": model.name, "settings": settings, "endpoint": endpoint_id(model)}
        journal = Journal(journal_path(out), header, resume)
    reused = len(journal.replies) if journal else 0
    rows = collect(runnable, model, journal, sleep, progress)

    results = []
    failures: Counter[str] = Counter()
    total_weight = 0.0
    passed_weight = 0.0
    default_weight = 1.0 / len(suite["tests"])
    weights = [float(test.get("weight", default_weight)) for test in runnable]
    # Plain sums give the reported rate. Only when they would overflow are weights divided by
    # the largest one first, which keeps the sums finite (the rate can then differ in the last digit).
    scale = 1.0 if math.isfinite(sum(weights)) else max(weights)
    for test, row, raw_weight in zip(runnable, rows, weights, strict=True):
        if "error" in row:
            results.append({**row, "passed": None, "checks": []})
            continue
        weight = raw_weight / scale
        total_weight += weight
        verdict = grade(test["rubric"], row["response"])
        if verdict["passed"]:
            passed_weight += weight
        for check in verdict["checks"]:
            if not check["passed"]:
                failures[check["check"]] += 1
        results.append({**row, **verdict})
    n_passed = sum(1 for r in results if r["passed"])
    errors = sum(1 for r in results if "error" in r)
    answered = len(results) - errors
    result = {
        "suite": suite.get("suite", "unnamed"),
        "suite_status": suite.get("status", ""),
        "suite_fingerprint": fingerprint,
        "grading_version": GRADING_VERSION,
        "model": model.name,
        "tests": len(results),
        # Rejecting a failing test raises the pass rate, so the run says how many were left out.
        "skipped_rejected": rejected,
        # Drafts too weak to tell an answer from a non-answer. They need a person first.
        "skipped_held_back": held,
        # Counted all the same: a person accepted or wrote them, or the suite was mined with --count-off-topic.
        "weak_tests_counted": sum(1 for test in runnable if counted_although(test)),
        "passed": n_passed,
        "errors": errors,
        "pass_rate": round(n_passed / answered, 4) if answered else None,
        "traffic_weighted_pass_rate": round(passed_weight / total_weight, 4) if total_weight else None,
        "failed_checks": dict(sorted(failures.items())),
    }
    if sample is not None:
        result["sample"] = {"tests": sample, "of": counted, "seed": sample_seed}
    if settings is not None:
        # Only real models: a clock time in a mock run would make stored reports differ on every rebuild.
        result["settings"] = settings
        result["started_utc"] = started
        result["finished_utc"] = datetime.now(UTC).isoformat(timespec="seconds")
        result["replies_reused_from_interrupted_run"] = reused
        result["usage"] = usage_totals(results)
    result["results"] = results
    if journal:
        try:
            dump_run(out, result)
        except OSError as exc:
            raise EvalsError(
                f"could not save {out.as_posix()}: {exc}. Every finished reply is kept in {journal.path.as_posix()}: "
                "fix the problem, then add --resume to save the result without asking again."
            ) from None
        if not errors:
            journal.close()
    return result
