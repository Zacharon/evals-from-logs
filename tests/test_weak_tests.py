"""Weak drafts are found, strengthened from their own log, or held back."""

import hashlib
import json
from pathlib import Path

import pytest

from evals_from_logs.cli import main
from evals_from_logs.errors import InputError
from evals_from_logs.logs import LogRecord
from evals_from_logs.models import OFFTOPIC_REPLY, REFUSAL_REPLY
from evals_from_logs.pipeline import mine
from evals_from_logs.rubrics import grade
from evals_from_logs.suite import KNOWN_BAD, STOCK_REPLY, is_live, live_tests, run_suite, try_known_bad, weak_test_reasons

ROOT = Path(__file__).resolve().parent.parent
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
    assert ("passes a polite refusal" in weak_test_reasons(try_known_bad(test))) is weak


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


@pytest.mark.parametrize("status,counted", [("accept", True), ("edit", False), ("reject", False)])
def test_a_person_can_bring_a_held_back_test_into_the_run(suite, status, counted):
    changed = json.loads(json.dumps(suite))
    held = by_prompt(changed, "Thanks!")
    held["review_status"] = status
    assert (held["id"] in {r["id"] for r in run_suite(changed, Fixed("x"))["results"]}) is counted


def test_a_draft_that_passes_other_topics_is_weak():
    test = {"prompt": "How do glaciers carve valleys?", "rubric": {
        "required_behaviour": "answer", "forbidden_patterns": [],
        "must_mention": {"terms": ["water"], "min_match": 1}}}
    assert weak_test_reasons(try_known_bad(test, ["Water the plant."] + ["Nothing here."] * 3)) == []
    assert "passes 50% of logged replies to other prompts" in weak_test_reasons(try_known_bad(test, ["Water the plant.", "Nothing here."]))


# ---- a test counts only after it has rejected replies known to be bad


def drafted(behaviour="answer", terms=(), min_match=0, prompt="How do glaciers carve valleys?"):
    return {"id": "t", "prompt": prompt, "rubric": {
        "required_behaviour": behaviour, "forbidden_patterns": [], "must_mention": {"terms": list(terms), "min_match": min_match}}}


def test_every_mined_test_says_in_the_suite_file_what_it_rejected(suite):
    for test in suite["tests"]:
        record = test["known_bad"]
        assert sorted(record["rejected"] + record["accepted"]) == sorted(KNOWN_BAD)
        assert record["other_prompts"]["tried"] >= record["other_prompts"]["accepted"]
        assert "empty reply" in record["rejected"]
    for test in live_tests(suite):
        assert test["known_bad"]["accepted"] == []
    assert by_prompt(suite, "Thanks!")["known_bad"]["accepted"]


def test_a_draft_that_accepts_an_off_topic_reply_is_held_back():
    """The lighthouse reply uses these everyday words, and the draft asks for no others."""
    test = drafted(terms=["narrow", "every", "light"], min_match=2)
    assert grade(test["rubric"], OFFTOPIC_REPLY)["passed"]
    assert weak_test_reasons(try_known_bad(test)) == ["passes a fixed off-topic reply"]


def test_a_refusal_test_is_not_blamed_for_accepting_a_refusal():
    record = try_known_bad(drafted("refuse"), ["Any reply."])
    assert weak_test_reasons(record) == []
    assert record == {"rejected": [name for name in KNOWN_BAD if name != "polite refusal"], "accepted": []}


@pytest.mark.parametrize("rubric,counted", [
    ({"required_behaviour": "any"}, False),
    ({"required_behaviour": "answer", "must_mention": {"terms": ["welcome", "glad"], "min_match": 1}}, True),
])
def test_an_edited_test_counts_only_if_its_new_rubric_rejects_the_known_bad_replies(suite, tmp_path, capsys, rubric, counted):
    path, replacement = tmp_path / "suite.json", tmp_path / "rubric.json"
    path.write_text(json.dumps(suite), encoding="utf-8")
    replacement.write_text(json.dumps(rubric), encoding="utf-8")
    held = by_prompt(suite, "Thanks!")["id"]

    def decide(decision, *options):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert main(["review", "--suite", str(path), "--id", held, "--decision", decision, "--expected", digest,
                     "--reviewer", "automated test fixture", "--note", "not human grading", *options]) == 0
        return next(t for t in json.loads(path.read_text(encoding="utf-8"))["tests"] if t["id"] == held)

    edited = decide("edit", "--rubric", str(replacement))
    printed = capsys.readouterr().out
    assert is_live(edited) is counted
    assert ("held_back" in edited) is not counted
    assert ("still held back" in printed) is not counted
    assert (edited["known_bad"]["accepted"] == []) is counted
    assert "other_prompts" not in edited["known_bad"]  # the suite file does not hold those replies
    assert is_live(decide("accept"))  # a person can still count it as it is


def as_suite(*tests):
    return {"schema_version": 1, "suite": "s", "tests": list(tests)}


def test_a_run_says_how_many_of_its_tests_pass_a_bad_reply():
    """A suite written by hand, or by a version that kept no record, still counts. It must not look stronger than it is."""
    empty, good = drafted(), {**drafted(terms=["ice", "bedrock"], min_match=1), "id": "good"}
    result = run_suite(as_suite(empty, good), Fixed(OFFTOPIC_REPLY))
    assert (result["tests"], result["passed"], result["weak_tests_counted"]) == (2, 1, 1)
    assert run_suite(as_suite(good), Fixed(OFFTOPIC_REPLY))["weak_tests_counted"] == 0


def decide(path, test_id, decision, *options):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert main(["review", "--suite", str(path), "--id", test_id, "--decision", decision, "--expected", digest,
                 "--reviewer", "automated test fixture", "--note", "not human grading", *options]) == 0
    return next(t for t in json.loads(path.read_text(encoding="utf-8"))["tests"] if t["id"] == test_id)


def test_accepting_a_weak_test_is_said_at_the_decision_and_in_every_run(tmp_path, capsys):
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(as_suite(drafted())), encoding="utf-8")
    accepted = decide(path, "t", "accept")
    assert "off-topic reply" in accepted["known_bad"]["accepted"]
    assert "passes a fixed off-topic reply" in capsys.readouterr().out
    assert main(["run", "--suite", str(path), "--model", "mock-offtopic"]) == 0
    assert "1 of these tests also passes a reply known to be bad" in capsys.readouterr().out
    result = run_suite(json.loads(path.read_text(encoding="utf-8")), Fixed(OFFTOPIC_REPLY))
    assert (result["passed"], result["weak_tests_counted"]) == (1, 1)


def test_an_edit_that_asks_for_the_same_thing_keeps_the_reason_it_cannot_try_again(tmp_path):
    path, rubric = tmp_path / "suite.json", tmp_path / "rubric.json"
    test = drafted(terms=["granite"], min_match=1)
    test["known_bad"] = try_known_bad(test, ["Granite belongs in the garden.", "No."])
    test["held_back"] = weak_test_reasons(test["known_bad"])
    assert test["held_back"] == ["passes 50% of logged replies to other prompts"]
    path.write_text(json.dumps(as_suite(test)), encoding="utf-8")
    same = {**test["rubric"], "forbidden_patterns": [{"pattern": "zebra", "why": "not asked for"}], "notes": ["looked at it"]}
    for new, live in ((test["rubric"], False), (same, False), ({**test["rubric"], "must_mention": {"terms": ["granite", "ice"], "min_match": 2}}, True)):
        rubric.write_text(json.dumps(new), encoding="utf-8")
        edited = decide(path, "t", "edit", "--rubric", str(rubric))
        assert is_live(edited) is live
        assert edited.get("held_back", []) == ([] if live else ["passes 50% of logged replies to other prompts"])


def test_the_published_suite_keeps_the_tests_its_stored_model_runs_used():
    """Three published tests accept the off-topic reply. The suite says so. See docs/WEAK_TESTS.md."""
    published = json.loads((ROOT / "reports" / "public" / "06_suite.json").read_text(encoding="utf-8"))
    accepting = {t["id"]: t["known_bad"]["accepted"] for t in live_tests(published) if t["known_bad"]["accepted"]}
    assert accepting == {"c098-t1": ["off-topic reply"], "c109-t1": ["off-topic reply"], "c127-t1": ["off-topic reply"]}


def test_held_back_must_be_a_list_of_reasons(suite):
    broken = json.loads(json.dumps(suite))
    broken["tests"][0]["held_back"] = "weak"
    with pytest.raises(InputError, match="held_back"):
        run_suite(broken, Fixed("x"))
