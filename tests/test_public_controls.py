"""The before and after numbers must come from untouched files and replies mining never saw."""

import json
import shutil
from pathlib import Path

import pytest

from evals_from_logs.errors import InputError
from scripts import public_controls
from scripts.fetch_public import select_other_replies

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "public"


def rows(name):
    return [json.loads(line) for line in (DATA / name).read_text(encoding="utf-8").splitlines()]


@pytest.fixture(scope="module")
def result():
    others = public_controls.load_other_replies(DATA)
    before, after = (public_controls.load_suite(ROOT / path) for path in (public_controls.BEFORE, public_controls.AFTER))
    return public_controls.compare(before, after, others)


def test_published_controls_are_what_the_committed_files_score(result):
    summary = json.loads((ROOT / "reports" / "public" / "summary.json").read_text(encoding="utf-8"))
    assert summary["controls"] == result
    assert public_controls.table(result) in (ROOT / "docs" / "WEAK_TESTS.md").read_text(encoding="utf-8")


def test_new_drafts_beat_the_old_drafts_of_the_same_tests(result):
    """Dropping tests alone must not explain the gain, in either direction."""
    old, new = result["before_same_tests"], result["after"]
    assert old["counted"] == new["counted"]
    for control in ("repeats_prompt", "stock_reply", "offtopic_reply", "other_topic"):
        assert new[control]["rate"] < old[control]["rate"]
    assert old["refusal"]["rate"] == new["refusal"]["rate"] == 0  # the grader catches it, whatever the draft
    assert new["same_prompt"]["rate"] > old["same_prompt"]["rate"]


def test_held_out_replies_were_never_mined():
    mined = {row["id"]: row for row in rows("oasst1.jsonl")}
    others = rows("oasst1_other_replies.jsonl")
    assert len({row["source_record_id"] for row in others}) == len(others)
    for row in others:
        source = mined[row["source_record_id"]]
        assert row["id"] not in {mined_row["id"] for mined_row in mined.values()}
        assert row["response"].strip() != source["response"].strip()


def test_changed_held_out_replies_are_refused(tmp_path):
    for name in ("oasst1_other_replies.jsonl", "provenance.json"):
        shutil.copy(DATA / name, tmp_path / name)
    with (tmp_path / "oasst1_other_replies.jsonl").open("a", encoding="utf-8") as handle:
        handle.write("\n")
    with pytest.raises(InputError, match="differs"):
        public_controls.load_other_replies(tmp_path)


def test_suites_with_different_prompts_are_not_compared():
    after = public_controls.load_suite(ROOT / public_controls.AFTER)
    other = {**after, "tests": [{**after["tests"][0], "prompt": "something else"}, *after["tests"][1:]]}
    with pytest.raises(InputError, match="different prompts"):
        public_controls.compare(other, after, public_controls.load_other_replies(DATA))


def test_other_reply_selection_skips_the_mined_reply_copies_and_ineligible_rows():
    def reply(mid, text, **changes):
        return {"message_id": mid, "text": text, "role": "assistant", "lang": "en", "synthetic": False, "parent_id": "root", **changes}

    sample = [{"id": "mined", "root_id": "root", "prompt": "question", "response": "The mined answer"}]
    unusable = [
        reply("mined", "The mined answer"), reply("copy", " The mined answer "),
        reply("german", "Antwort", lang="de"), reply("made", "Synthetic", synthetic=True),
        reply("gone", "Deleted", deleted=True), reply("user", "Not an answer", role="prompter"),
        reply("stranger", "Other prompt", parent_id="elsewhere"),
    ]
    assert select_other_replies(unusable, sample) == []
    rows = unusable + [reply(f"good-{i}", f"Second answer {i}") for i in range(5)]
    picked = select_other_replies(rows, sample)
    assert len(picked) == 1 and picked[0]["source_record_id"] == "mined" and picked[0]["id"].startswith("good-")
    assert picked == select_other_replies(list(reversed(rows)), sample)
