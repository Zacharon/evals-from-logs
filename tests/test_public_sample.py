"""Public sampling is reproducible, distinct by prompt, and human-root-only."""

import copy
import json
from pathlib import Path

import pytest

from scripts.fetch_public import SEED, redact_public_paths, select_sample


def message(mid: str, text: str, role: str = "prompter", parent: str | None = None, **changes) -> dict:
    row = {"message_id": mid, "text": text, "role": role, "lang": "en", "synthetic": False}
    if parent is not None:
        row["parent_id"] = parent
    row.update(changes)
    return row


def pair(mid: str, text: str, **changes) -> list[dict]:
    return [message(mid, text, **changes), message(mid + "-a", "Human reply", "assistant", mid)]


def test_sample_is_seeded_and_independent_of_export_order():
    rows = [row for i in range(30) for row in pair(str(i), f"Distinct topic {i}")]
    first, stats = select_sample(rows, count=8)
    reordered, _ = select_sample(list(reversed(rows)), count=8)
    another, _ = select_sample(rows, count=8, seed=SEED + 1)
    assert first == reordered
    assert first != another
    assert stats["eligible_distinct_prompts"] == 30
    assert len({row["prompt"] for row in first}) == 8
    assert [row["root_id"] for row in first] != [str(i) for i in range(8)]


def test_alternative_replies_do_not_inflate_sample_or_traffic():
    rows = pair("one", " Same   Prompt ") + pair("duplicate", "same prompt") + pair("two", "Another topic")
    rows.extend(message(f"extra-{i}", f"Reply {i}", "assistant", "one") for i in range(20))
    sample, stats = select_sample(rows, count=2)
    assert stats["eligible_root_ids"] == 3
    assert stats["eligible_distinct_prompts"] == 2
    assert len(sample) == 2
    assert stats["replies_per_prompt"] == 1
    assert sample == select_sample(list(reversed(rows)), count=2)[0]


@pytest.mark.parametrize("changes", [{"lang": "de"}, {"synthetic": True}, {"deleted": True}, {"text": " "}])
@pytest.mark.parametrize("target", [0, 1])
def test_sample_excludes_ineligible_roots_and_replies(changes, target):
    bad = pair("bad", "Ineligible topic")
    bad[target].update(changes)
    sample, _ = select_sample(pair("good", "Eligible topic") + bad, count=1)
    assert sample[0]["root_id"] == "good"


def test_sample_excludes_followups_and_refuses_short_population():
    rows = pair("root", "Root topic")
    rows.extend([
        message("followup", "Followup topic", parent="root-a"),
        message("followup-a", "Followup answer", "assistant", "followup"),
    ])
    with pytest.raises(ValueError, match="found 1"):
        select_sample(rows, count=2)


def test_public_path_redaction_preserves_membership_and_other_text():
    path = "Z:" + chr(92) + "public" + chr(92) + "tool.exe"
    sample = [{"id": "reply", "root_id": "root", "prompt": "Explain PATH", "response": f"Installed in '{path}' then run it."}]
    before = copy.deepcopy(sample)
    assert redact_public_paths(sample) == 1
    assert sample[0]["id"] == before[0]["id"]
    assert sample[0]["prompt"] == before[0]["prompt"]
    assert sample[0]["response"] == "Installed in '[PUBLIC_WINDOWS_PATH]' then run it."


def test_committed_public_sample_matches_provenance():
    import hashlib

    root = Path(__file__).resolve().parent.parent / "data" / "public"
    provenance = json.loads((root / "provenance.json").read_text(encoding="utf-8"))
    raw = (root / "oasst1.jsonl").read_bytes()
    rows = [json.loads(line) for line in raw.splitlines()]
    assert hashlib.sha256(raw).hexdigest() == provenance["sample_sha256"]
    assert len(rows) == provenance["stats"]["sample_records"] == 300
    assert len({row["root_id"] for row in rows}) == 300
    assert len({" ".join(row["prompt"].casefold().split()) for row in rows}) == 300
    assert [row["root_id"] for row in rows] == provenance["selected_root_ids"]
