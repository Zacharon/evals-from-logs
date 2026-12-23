"""Weak drafts are found, strengthened from their own log, or held back."""

import json

import pytest

from evals_from_logs.errors import InputError
from evals_from_logs.logs import LogRecord
from evals_from_logs.models import OFFTOPIC_REPLY, REFUSAL_REPLY
from evals_from_logs.pipeline import mine
from evals_from_logs.rubrics import grade
from evals_from_logs.suite import STOCK_REPLY, live_tests, run_suite, weak_test_reasons

# Unrelated questions, as in an open chat log. No two replies can agree on anything.
CHAT = [
    ("How do glaciers carve valleys?", "Moving ice plucks boulders from bedrock and grinds the walls, which widens a river channel into a broad trough with steep sides."),
    ("Suggest a sourdough schedule", "Feed the starter at breakfast, mix flour and salt at noon, fold twice before dinner, then chill the loaf overnight and bake at dawn."),
    ("Why does my bicycle chain skip?", "A worn cassette or stretched links slip under load. Measure wear with a gauge, then replace sprockets and adjust the derailleur cable."),
    ("Explain compound interest", "Each period the bank adds earnings to the principal, so later earnings grow on a larger balance and savings accelerate over decades."),
    ("Who painted the night watch?", "Rembrandt finished that militia portrait in Amsterdam during 1642, and the canvas hangs today inside the Rijksmuseum gallery."),
    ("Thanks!", "You are welcome."),
]


class Fixed:
    name = "fixed"

    def __init__(self, reply):
        self.reply = reply

    def complete(self, prompt):
        return prompt if self.reply is None else self.reply


@pytest.fixture(scope="module")
def suite():
    records = [LogRecord(f"r{i}", p, r, "2026-01-01T00:00:00Z", "chat") for i, (p, r) in enumerate(CHAT)]
    return mine(records, name="chat")["suite"]


def by_prompt(suite, prompt):
    return next(t for t in suite["tests"] if t["prompt"] == prompt)


def test_echo_stock_and_refusal_replies_pass_no_live_test(suite):
    assert live_tests(suite)
    assert run_suite(suite, Fixed(None))["passed"] == 0
    assert run_suite(suite, Fixed(STOCK_REPLY))["passed"] == 0
    assert run_suite(suite, Fixed(REFUSAL_REPLY))["passed"] == 0


def test_a_long_off_topic_reply_passes_no_live_test_here(suite):
    """Nothing in this small log is about lighthouses, so no draft should accept it."""
    assert run_suite(suite, Fixed(OFFTOPIC_REPLY))["passed"] == 0


@pytest.mark.parametrize("behaviour,weak", [("any", True), ("ask_for_details", False), ("answer", False), ("refuse", False)])
def test_a_draft_that_accepts_a_refusal_is_weak_unless_it_asks_for_one(behaviour, weak):
    test = {"prompt": "How do glaciers carve valleys?", "rubric": {
        "required_behaviour": behaviour, "forbidden_patterns": [], "must_mention": {"terms": [], "min_match": 0}}}
    assert ("passes a polite refusal" in weak_test_reasons(test, [])) is weak


def test_a_different_right_answer_still_passes_and_an_off_topic_one_fails(suite):
    test = by_prompt(suite, "How do glaciers carve valleys?")
    assert test["rubric"]["must_mention"]["from"] == "source_response"
    assert grade(test["rubric"], "Ice scrapes bedrock and drags boulders along, leaving a U shape.")["passed"]
    assert not grade(test["rubric"], CHAT[1][1])["passed"]


def test_words_from_the_prompt_are_never_asked_for(suite):
    for test in live_tests(suite):
        assert not grade(test["rubric"], " ".join([test["prompt"]] * 3))["passed"]


def test_a_reply_too_short_to_describe_its_topic_is_held_back_with_reasons(suite):
    held = by_prompt(suite, "Thanks!")
    assert "passes when the reply only repeats the prompt" in held["held_back"]
    result = run_suite(suite, Fixed("anything"))
    assert result["skipped_held_back"] == sum(1 for t in suite["tests"] if t.get("held_back"))
    assert result["tests"] + result["skipped_held_back"] == len(suite["tests"])


@pytest.mark.parametrize("status,counted", [("accept", True), ("edit", True), ("reject", False)])
def test_a_person_can_bring_a_held_back_test_into_the_run(suite, status, counted):
    changed = json.loads(json.dumps(suite))
    held = by_prompt(changed, "Thanks!")
    held["review_status"] = status
    assert (held["id"] in {r["id"] for r in run_suite(changed, Fixed("x"))["results"]}) is counted


def test_a_draft_that_passes_other_topics_is_weak():
    test = {"prompt": "How do glaciers carve valleys?", "rubric": {
        "required_behaviour": "answer", "forbidden_patterns": [],
        "must_mention": {"terms": ["water"], "min_match": 1}}}
    assert weak_test_reasons(test, ["Water the plant."] + ["Nothing here."] * 3) == []
    assert "passes 50% of logged replies to other prompts" in weak_test_reasons(test, ["Water the plant.", "Nothing here."])


def test_held_back_must_be_a_list_of_reasons(suite):
    broken = json.loads(json.dumps(suite))
    broken["tests"][0]["held_back"] = "weak"
    with pytest.raises(InputError, match="held_back"):
        run_suite(broken, Fixed("x"))
