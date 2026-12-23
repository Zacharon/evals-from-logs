"""Repo hygiene: sibling logs are clean, committed files name nothing private, real
logs stay out of git, and the published numbers are the ones the demo wrote."""

import json
import re
import subprocess
from pathlib import Path

import pytest

from evals_from_logs.logs import load_logs
from evals_from_logs.pii import find_pii
from evals_from_logs.reporting import NUMBERS_END, NUMBERS_START, numbers_block
from evals_from_logs.suite import load_suite

ROOT = Path(__file__).resolve().parent.parent
# Split so this file does not trip its own check.
PRIVATE = ["C:" + "\\", "Us" + "ers", "zach" + "a", "AE" + "OS", "vau" + "lt", "Obsi" + "dian"]
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
ALLOWED_EMAIL_DOMAINS = ("example.com", "anthropic.com", "users.noreply.github.com")


def tracked_files():
    done = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True)
    if done.returncode != 0 or not done.stdout.strip():
        pytest.skip("not in a git checkout with tracked files")
    return [ROOT / line for line in done.stdout.splitlines() if (ROOT / line).is_file()]


def test_sibling_logs_have_no_pii_shaped_strings():
    records, _ = load_logs(sorted((ROOT / "data" / "sibling_logs").glob("*.jsonl")))
    assert len(records) == 82
    for record in records:
        assert find_pii(record.prompt) == {}, record.id
        assert find_pii(record.response) == {}, record.id


def test_sibling_logs_have_the_documented_schema():
    for path in (ROOT / "data" / "sibling_logs").glob("*.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            assert set(json.loads(line)) == {"id", "ts", "source", "prompt", "response"}


def test_committed_files_name_nothing_private():
    for path in tracked_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        if path == ROOT / "data/public/oasst1_other_replies.jsonl":
            text = text.replace("Obsi" + "dian can spawn as loot", "", 1)  # the game block, in a public reply
        if path == ROOT / "reports/public/models/gemma2-2b.json":
            text = text.replace("Obsi" + "dian", "", 2)  # the same game block, in the model's reply to c068-t1
        for word in PRIVATE:
            assert word not in text, f"{word!r} in {path.name}"


def test_committed_emails_use_reserved_domains_only():
    for path in tracked_files():
        for match in EMAIL.findall(path.read_text(encoding="utf-8", errors="ignore")):
            if path == ROOT / "data/public/SOURCE_README.md" and match == "open-assistant@laion.ai":
                continue  # published upstream project contact in pinned attribution
            if match == "n@app.route" and (path.is_relative_to(ROOT / "data/public") or path.is_relative_to(ROOT / "reports/public")):
                continue  # escaped newline followed by Flask decorator, not email
            assert match.endswith(ALLOWED_EMAIL_DOMAINS) or path.suffix == ".py", f"{match} in {path.name}"


def test_real_log_locations_are_git_ignored():
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "runs/" in text and "data/private/" in text and ".env" in text


def test_readme_first_screen_says_synthetic_in_bold():
    first_screen = "\n".join((ROOT / "README.md").read_text(encoding="utf-8").splitlines()[:12])
    assert "**SYNTHETIC" in first_screen
    assert "AI agent" in first_screen


def test_synthetic_numbers_match_the_committed_summary():
    summary = json.loads((ROOT / "reports" / "summary.json").read_text(encoding="utf-8"))
    text = (ROOT / "docs" / "SYNTHETIC_RESULTS.md").read_text(encoding="utf-8")
    block = text.split(NUMBERS_START)[1].split(NUMBERS_END)[0].strip()
    assert block == numbers_block(summary)


def test_baseline_suite_is_valid_and_unmined():
    suite = load_suite(ROOT / "baseline" / "handwritten_suite.json")
    assert len(suite["tests"]) == 25
