"""Try the public draft suite on replies whose right verdict is known in advance.

Run python -m scripts.public_controls from the repository root. It compares the
suite this repository published before the weak-test fix with the current one.
Both are graded by the same code, on the same replies, with no model request.

    repeats the prompt        should fail
    stock reply, no content   should fail
    polite refusal            should fail, unless the test asks for a refusal
    fixed off-topic reply     should fail
    human answer, other topic should fail
    human answer, same prompt should pass

The human answers are second replies from the same source. Mining never saw them.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from evals_from_logs.errors import InputError
from evals_from_logs.models import OFFTOPIC_REPLY, REFUSAL_REPLY
from evals_from_logs.reporting import pct
from evals_from_logs.rubrics import grade
from evals_from_logs.suite import STOCK_REPLY, held_back_stats, live_tests, load_suite

DATA = Path("data/public")
BEFORE = Path("reports/public/before/06_suite.json")
AFTER = Path("reports/public/06_suite.json")
# Each test meets three answers to other prompts, taken this many places further on.
OTHER_TOPIC_STEPS = (37, 71, 113)
LABELS = {
    "repeats_prompt": ("Reply only repeats the prompt", "fail"),
    "stock_reply": ("Stock reply with no content", "fail"),
    "refusal": ("Polite refusal, on tests that want an answer", "fail"),
    "offtopic_reply": ("Confident reply about lighthouses", "fail"),
    "other_topic": ("Human answer to a different prompt", "fail"),
    "same_prompt": ("Another human's answer to the same prompt", "pass"),
}


def load_other_replies(data: Path = DATA) -> list[dict]:
    payload = (data / "oasst1_other_replies.jsonl").read_bytes()
    expected = json.loads((data / "provenance.json").read_text(encoding="utf-8"))["other_replies"]["sha256"]
    if hashlib.sha256(payload).hexdigest() != expected:
        raise InputError("oasst1_other_replies.jsonl differs from provenance.json")
    return [json.loads(line) for line in payload.decode("utf-8").splitlines()]


def _rate(verdicts: list[bool]) -> dict:
    return {"passed": sum(verdicts), "tried": len(verdicts), "rate": round(sum(verdicts) / len(verdicts), 4) if verdicts else None}


def score(suite: dict, others: list[dict]) -> dict:
    """Pass counts for each control over the tests a run would count."""
    tests = live_tests(suite)
    place = {row["source_record_id"]: i for i, row in enumerate(others)}
    matched = [test for test in tests if test["source_record_id"] in place]

    def passes(test: dict, reply: str) -> bool:
        return grade(test["rubric"], reply)["passed"]

    return {
        "tests": len(suite["tests"]),
        "counted": len(tests),
        **held_back_stats(suite),
        "repeats_prompt": _rate([passes(t, t["prompt"]) for t in tests]),
        "stock_reply": _rate([passes(t, STOCK_REPLY) for t in tests]),
        "refusal": _rate([passes(t, REFUSAL_REPLY) for t in tests if t["rubric"]["required_behaviour"] != "refuse"]),
        "offtopic_reply": _rate([passes(t, OFFTOPIC_REPLY) for t in tests]),
        "other_topic": _rate([
            passes(t, others[(place[t["source_record_id"]] + step) % len(others)]["response"])
            for t in matched for step in OTHER_TOPIC_STEPS
        ]),
        "same_prompt": _rate([passes(t, others[place[t["source_record_id"]]]["response"]) for t in matched]),
    }


def compare(before: dict, after: dict, others: list[dict]) -> dict:
    """Both suites, and what became of the tests that used to pass a repeated prompt."""
    echoed = {t["id"] for t in live_tests(before) if grade(t["rubric"], t["prompt"])["passed"]}
    now_live = {t["id"] for t in live_tests(after)}
    if {t["id"]: t["prompt"] for t in before["tests"]} != {t["id"]: t["prompt"] for t in after["tests"]}:
        raise InputError("the two suites hold different prompts, so they cannot be compared test by test")
    kept = [t for t in after["tests"] if t["id"] in echoed & now_live]
    return {
        "before": score(before, others),
        # The old drafts of the tests that still count: shows what holding tests back does not explain.
        "before_same_tests": score({**before, "tests": [t for t in before["tests"] if t["id"] in now_live]}, others),
        "after": score(after, others),
        "tests_that_passed_a_repeated_prompt_before": {
            "total": len(echoed),
            "strengthened_and_counted": len(kept),
            "held_back": len(echoed) - len(kept),
        },
    }


def table(result: dict) -> str:
    columns = [result["before"], result["before_same_tests"], result["after"]]
    after = columns[-1]
    fate = result["tests_that_passed_a_repeated_prompt_before"]

    def cell(row: dict) -> str:
        return f"{pct(row['rate'])} ({row['passed']} of {row['tried']})"

    lines = [
        f"| Reply given to the tests | Should | Before, all tests | Before, the {after['counted']} that still count | After |",
        "|---|---|---|---|---|",
    ]
    lines += [f"| {label} | {want} | " + " | ".join(cell(column[key]) for column in columns) + " |" for key, (label, want) in LABELS.items()]
    lines += [
        "",
        f"{after['tests_held_back']} of {after['tests']} tests, {pct(after['traffic_held_back'])} of the log traffic, "
        "are now held back as too weak. A run skips them until a person writes the missing check.",
        f"Of the {fate['total']} tests that used to pass a repeated prompt, {fate['strengthened_and_counted']} "
        f"now ask for content and count, and {fate['held_back']} are held back.",
    ]
    return "\n".join(lines)


def run() -> dict:
    return compare(load_suite(BEFORE), load_suite(AFTER), load_other_replies())


if __name__ == "__main__":
    print(table(run()))
