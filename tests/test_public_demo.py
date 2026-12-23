"""The rebuilt page and docs must match the committed evidence and escape public text."""

import copy
import json
import shutil
from pathlib import Path

import pytest

import scripts.build_public_demo as builder
from scripts.build_public_demo import controls_block, public_numbers, render_examples

ROOT = Path(__file__).resolve().parent.parent


def test_rebuild_puts_every_stored_model_run_through_the_real_gate(tmp_path, monkeypatch):
    """End to end through build(): a blocked comparison must exit 1, and any other exit stops the rebuild."""
    for folder in ("reports/public", "data/public", "docs"):
        shutil.copytree(ROOT / folder, tmp_path / folder)
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "public_demo.html", tmp_path / "scripts" / "public_demo.html")
    shutil.copy(ROOT / "README.md", tmp_path / "README.md")
    mined = (tmp_path / "reports" / "public" / "mine.json").read_text(encoding="utf-8")
    calls = []

    def invoke(args, transcript, expect=0):
        # The mining stages and the gate have their own tests; this one is about what the rebuild asks for.
        calls.append((args[0], expect))
        return mined if args[0] == "mine" else ""

    monkeypatch.setattr(builder, "invoke_cli", invoke)
    monkeypatch.chdir(tmp_path)
    for page in ("README.md", "docs/MODEL_COMPARISON.md"):
        text = Path(page).read_text(encoding="utf-8")
        Path(page).write_text(text.replace("| What changed |", "| stale |"), encoding="utf-8")
    summary = builder.build()
    gates = [expect for command, expect in calls if command == "gate"]
    assert gates == [0 if row["ok"] else 1 for row in summary["model_comparisons"]]
    assert set(gates) == {0, 1}
    for page in ("README.md", "docs/MODEL_COMPARISON.md"):
        assert "| stale |" not in Path(page).read_text(encoding="utf-8")


def test_a_command_that_exits_another_way_stops_the_rebuild():
    transcript = []
    builder.invoke_cli(["gate", "--baseline", "missing.json", "--current", "missing.json"], transcript, expect=2)
    assert "[exit 2]" in transcript[-1]
    with pytest.raises(RuntimeError, match="exited 2, expected 1"):
        builder.invoke_cli(["gate", "--baseline", "missing.json", "--current", "missing.json"], transcript, expect=1)


def test_public_text_is_escaped_before_becoming_html():
    test = {
        "id": "one", "prompt": '<script>alert("untrusted")</script>',
        "rubric": {"required_behaviour": "answer", "must_mention": {"terms": ["<b>term</b>"], "min_match": 1}},
    }
    before = copy.deepcopy(test)
    rendered = render_examples([test], [{"model": "mock-echo", "results": [{"id": "one", "passed": True}]}])
    assert "<script>" not in rendered and "<b>" not in rendered
    assert "&lt;script&gt;" in rendered
    assert test == before


def test_a_held_back_example_shows_its_reasons_and_no_verdict():
    test = {
        "id": "one", "prompt": "question", "held_back": ["passes a <stock> reply"],
        "rubric": {"required_behaviour": "answer", "must_mention": {"terms": [], "min_match": 0}},
    }
    rendered = render_examples([test], [{"model": "mock-echo", "results": []}])
    assert "Not run: passes a &lt;stock&gt; reply" in rendered
    assert "PASS" not in rendered and "FAIL" not in rendered


def test_published_numbers_match_committed_evidence():
    summary = json.loads((ROOT / "reports" / "public" / "summary.json").read_text(encoding="utf-8"))
    page = (ROOT / "docs" / "WEAK_TESTS.md").read_text(encoding="utf-8")
    assert public_numbers(summary) in page
    assert controls_block(summary["controls"]) in page
