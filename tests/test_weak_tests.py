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
from evals_from_logs.suite import KNOWN_BAD, NO_STRICTER, STOCK_REPLY, is_live, live_tests, run_suite, try_known_bad, weak_test_reasons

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
    # The suite file does not hold those replies, so nothing is claimed about a rubric that was not tried on them.
    assert "other_prompts" not in edited["known_bad"]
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
    assert "1 of these tests is weak and counts all the same" in capsys.readouterr().out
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
        said = "passes 50% of logged replies to other prompts"
        assert edited.get("held_back", []) == ([] if live else [said if new is test["rubric"] else NO_STRICTER.format(said)])


def held_for_other_prompts(*terms, needed=1, behaviour="answer"):
    """Held back only because of logged replies to other prompts, which the suite does not hold."""
    test = drafted(behaviour, terms, needed)
    test["known_bad"] = {"rejected": list(KNOWN_BAD), "accepted": [], "other_prompts": {"tried": 2, "accepted": 1}}
    return {**test, "held_back": ["passes 50% of logged replies to other prompts"]}


def test_accepting_a_test_that_passes_other_topics_is_said_in_every_run(tmp_path, capsys):
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(as_suite(held_for_other_prompts("granite"))), encoding="utf-8")
    decide(path, "t", "accept")
    assert "passes 50% of logged replies to other prompts" in capsys.readouterr().out
    result = run_suite(json.loads(path.read_text(encoding="utf-8")), Fixed("Granite belongs in the garden."))
    assert (result["passed"], result["weak_tests_counted"]) == (1, 1)


def edited_to(tmp_path, test, behaviour, terms, needed):
    path, rubric = tmp_path / "suite.json", tmp_path / "rubric.json"
    path.write_text(json.dumps(as_suite(test)), encoding="utf-8")
    rubric.write_text(json.dumps({"required_behaviour": behaviour, "must_mention": {"terms": terms, "min_match": needed}}), encoding="utf-8")
    return decide(path, "t", "edit", "--rubric", str(rubric))


@pytest.mark.parametrize("behaviour,terms,needed", [
    ("answer", ["granite", "granite"], 1), ("answer", ["granite", "granite"], 2), ("answer", ["granites"], 1),
    ("answer", ["granite", "basalt"], 1), ("answer", ["granite", "the"], 2), ("any", ["granite"], 1),
])
def test_an_edit_that_the_same_words_still_satisfy_stays_held_back(tmp_path, capsys, behaviour, terms, needed):
    edited = edited_to(tmp_path, held_for_other_prompts("granite"), behaviour, terms, needed)
    assert not is_live(edited)
    # The number belongs to the earlier rubric. Three of these ask for the same as it did, in other words.
    assert edited["held_back"][0] == NO_STRICTER.format("passes 50% of logged replies to other prompts")
    said = capsys.readouterr().out
    assert "still held back" in said and "was not tried on them" in said


@pytest.mark.parametrize("behaviour,terms,needed", [("answer", ["granite", "ice"], 2), ("answer", ["bedrock"], 1), ("escalate", ["granite"], 1)])
def test_an_edit_that_asks_for_more_counts_and_says_what_was_not_tried(tmp_path, capsys, behaviour, terms, needed):
    edited = edited_to(tmp_path, held_for_other_prompts("granite"), behaviour, terms, needed)
    assert is_live(edited) and "held_back" not in edited
    assert "not tried on the logged replies to other prompts" in capsys.readouterr().out


def test_an_edit_with_a_word_the_grader_can_never_find_is_refused(tmp_path, capsys):
    path, rubric = tmp_path / "suite.json", tmp_path / "rubric.json"
    path.write_text(json.dumps(as_suite(held_for_other_prompts("granite"))), encoding="utf-8")
    rubric.write_text(json.dumps({"required_behaviour": "answer", "must_mention": {"terms": ["Granite", "node.js", "ice sheet"], "min_match": 1}}), encoding="utf-8")
    before = path.read_bytes()
    assert main(["review", "--suite", str(path), "--id", "t", "--decision", "edit", "--expected", hashlib.sha256(before).hexdigest(),
                 "--reviewer", "automated test fixture", "--note", "not human grading", "--rubric", str(rubric)]) == 1
    assert "['Granite', 'node.js'] would never be found" in capsys.readouterr().err
    assert path.read_bytes() == before


def test_two_edits_do_not_wash_out_what_was_found_before(tmp_path, capsys):
    """The first edit fails for another reason. The second brings back the rubric that passed replies to other prompts."""
    path, rubric = tmp_path / "suite.json", tmp_path / "rubric.json"
    path.write_text(json.dumps(as_suite(held_for_other_prompts("granite"))), encoding="utf-8")

    def edit(terms, needed):
        rubric.write_text(json.dumps({"required_behaviour": "answer", "must_mention": {"terms": terms, "min_match": needed}}), encoding="utf-8")
        return decide(path, "t", "edit", "--rubric", str(rubric)), capsys.readouterr().out

    test, said = edit(["narrow", "every", "light"], 2)
    assert test["held_back"] == ["passes a fixed off-topic reply"]
    assert "still held back" in said and "not tried on the logged replies to other prompts" in said
    test, said = edit(["granite"], 1)
    assert test["held_back"] == ["passes 50% of logged replies to other prompts"] and not is_live(test)
    assert test["known_bad"]["other_prompts"] == {"tried": 2, "accepted": 1}
    test, said = edit(["granite", "ice"], 2)
    assert is_live(test) and "not tried on the logged replies" in said
    decide(path, "t", "accept")
    assert run_suite(json.loads(path.read_text(encoding="utf-8")), Fixed("x"))["weak_tests_counted"] == 0


def test_a_count_is_only_kept_for_the_rubric_it_was_measured_with(tmp_path, capsys):
    """A rubric that passed none of the replies says nothing about a looser one."""
    test = drafted("answer", ["granite", "cedar"], 2)
    test["known_bad"] = {"rejected": list(KNOWN_BAD), "accepted": [], "other_prompts": {"tried": 4, "accepted": 0}}
    edited = edited_to(tmp_path, test, "answer", ["granite"], 1)
    assert is_live(edited) and "other_prompts" not in edited["known_bad"]
    assert "not tried on the logged replies to other prompts" in capsys.readouterr().out
    edited = edited_to(tmp_path, test, "answer", ["granite", "cedar"], 2)
    assert edited["known_bad"]["other_prompts"] == {"tried": 4, "accepted": 0}
    assert "not tried" not in capsys.readouterr().out


def test_a_second_loose_edit_names_the_first_measurement_once(tmp_path):
    path, rubric = tmp_path / "suite.json", tmp_path / "rubric.json"
    path.write_text(json.dumps(as_suite(held_for_other_prompts("granite"))), encoding="utf-8")
    for terms in (["granite", "basalt"], ["granite", "basalt", "marble"]):
        rubric.write_text(json.dumps({"required_behaviour": "answer", "must_mention": {"terms": terms, "min_match": 1}}), encoding="utf-8")
        assert decide(path, "t", "edit", "--rubric", str(rubric))["held_back"] == [NO_STRICTER.format("passes 50% of logged replies to other prompts")]


def test_a_damaged_review_history_is_an_error_not_a_pass(tmp_path, capsys):
    path, rubric = tmp_path / "suite.json", tmp_path / "rubric.json"
    rubric.write_text(json.dumps({"required_behaviour": "answer", "must_mention": {"terms": ["ice"], "min_match": 1}}), encoding="utf-8")
    path.write_text(json.dumps({**as_suite(held_for_other_prompts("granite")), "review_history": [{"test_id": "t", "before": {"id": "t"}}]}), encoding="utf-8")
    assert main(["review", "--suite", str(path), "--id", "t", "--decision", "edit", "--expected", hashlib.sha256(path.read_bytes()).hexdigest(),
                 "--reviewer", "automated test fixture", "--note", "not human grading", "--rubric", str(rubric)]) == 1
    assert "review_history of t cannot be read" in capsys.readouterr().err


def test_raising_the_number_of_words_is_a_real_change(tmp_path):
    assert is_live(edited_to(tmp_path, held_for_other_prompts("granite", "ice"), "answer", ["granite", "ice"], 2))
    many = [f"word{chr(97 + n)}" for n in range(24)]
    assert not is_live(edited_to(tmp_path, held_for_other_prompts(*many, needed=12), "answer", many, 12))
    assert is_live(edited_to(tmp_path, held_for_other_prompts(*many, needed=12), "answer", ["bedrock"], 1))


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
