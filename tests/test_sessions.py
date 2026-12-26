"""Agent session files become a log for `mine` and a list of failures to check. All sessions here are made up."""

import json
from pathlib import Path

import pytest

from evals_from_logs.cli import main
from evals_from_logs.logs import load_logs
from evals_from_logs.sessions import correction_signal

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "sessions"
CLAUDE = "claude-code-session.jsonl"
CODEX = "codex-rollout.jsonl"


def sessions(capsys, out, *inputs, code=0):
    assert main(["sessions", "--input", *map(str, inputs), "--out", str(out), "--json"]) == code
    return json.loads(capsys.readouterr().out)


def outputs(out):
    log = [json.loads(line) for line in (out / "agent_log.jsonl").read_text(encoding="utf-8").splitlines()]
    return log, json.loads((out / "failure_candidates.json").read_text(encoding="utf-8"))


@pytest.fixture
def both(tmp_path, capsys):
    result = sessions(capsys, tmp_path / "out", FIXTURES)
    return result, *outputs(tmp_path / "out")


def claude_line(kind, content, **extra):
    return {"type": kind, "sessionId": "s", "timestamp": "2026-12-01T00:00:00Z", "message": {"role": kind, "content": content}, **extra}


def write_session(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


# ---- the log for mine


def test_the_log_is_accepted_by_mine_and_pairs_each_request_with_its_final_reply(both, tmp_path):
    result, log, _ = both
    records, stats = load_logs([tmp_path / "out" / "agent_log.jsonl"])
    assert stats["skipped"] == [] and len(records) == result["stats"]["requests"] == 8
    by_id = {row["id"]: row for row in log}
    first = by_id[f"{CLAUDE}:2"]
    assert first["prompt"].startswith("The checkout total ignores the discount code.")
    assert first["response"].startswith("The coupon percentage was read after rounding")
    assert first["source"] == "claude-code" and first["ts"] == "2026-12-01T09:01:00.000Z"
    trail = by_id[f"{CODEX}:5"]
    assert trail["source"] == "codex" and trail["response"].startswith("Tracks without altitude now load.")


def test_hidden_and_injected_text_never_reaches_a_file(both, tmp_path):
    written = "".join(path.read_text(encoding="utf-8") for path in (tmp_path / "out").iterdir())
    for text in ("Private reasoning", "Hidden instructions", "Added by the harness", "I will run the cart tests first", "I will look at the parser"):
        assert text not in written


def test_a_turn_that_ends_in_a_tool_call_has_no_final_reply(tmp_path, capsys):
    path = write_session(tmp_path / "a.jsonl", [
        claude_line("user", "Rename the column"),
        claude_line("assistant", [{"type": "text", "text": "Let me look at the schema."}]),
        claude_line("assistant", [{"type": "tool_use", "id": "t", "name": "Read", "input": {}}]),
    ])
    result = sessions(capsys, tmp_path / "out", path)
    assert outputs(tmp_path / "out")[0][0]["response"] == ""
    assert result["stats"]["requests_without_reply"] == 1


# ---- failure candidates


def pick(review, *fields):
    return [tuple(c.get(f) for f in fields) for c in review["candidates"]]


def test_candidates_point_to_their_source_lines(both):
    result, _, review = both
    assert pick(review, "kind", "file", "line", "record") == [
        ("repeated_failure", CLAUDE, 6, f"{CLAUDE}:2"),
        ("user_correction", CLAUDE, 14, f"{CLAUDE}:2"),
        ("command_failed", CLAUDE, 16, f"{CLAUDE}:14"),
        ("command_failed", CODEX, 9, f"{CODEX}:5"),
        ("command_failed", CODEX, 19, f"{CODEX}:17"),
        ("user_correction", CODEX, 24, f"{CODEX}:17"),
    ]
    assert result["stats"]["candidates"] == {"command_failed": 3, "repeated_failure": 1, "user_correction": 2}
    source = (FIXTURES / CLAUDE).read_text(encoding="utf-8").split("\n")
    assert "Exit code 2" in source[16 - 1] and "No, that's wrong" in source[14 - 1]


def test_a_repeated_failure_lists_every_line_and_whether_the_command_passed_later(both):
    repeated = both[2]["candidates"][0]
    assert repeated["lines"] == [6, 8] and repeated["exit_code"] == 1 and repeated["passed_later"] is True
    assert repeated["last_line"] == "1 failed, 4 passed in 0.29s"
    assert pick(both[2], "command", "exit_code", "passed_later")[2:5] == [
        ("npm run typecheck", 2, False), ("cargo test importer", 101, True),
        ("sqlite3 trails.db 'select city from routes'", 1, False),
    ]


def test_a_failure_after_a_pass_is_a_new_failure_not_a_repeat(tmp_path, capsys):
    rows = [claude_line("user", "Fix the build")]
    for number, code in enumerate([1, 0, 1]):
        rows.append(claude_line("assistant", [{"type": "tool_use", "id": f"t{number}", "name": "Bash", "input": {"command": "make"}}]))
        rows.append(claude_line("user", [{"type": "tool_result", "tool_use_id": f"t{number}", "is_error": bool(code),
                                          "content": "Exit code 1\nboom" if code else "done"}]))
    sessions(capsys, tmp_path / "out", write_session(tmp_path / "a.jsonl", rows))
    assert pick(outputs(tmp_path / "out")[1], "kind", "line", "passed_later") == [("command_failed", 3, True), ("command_failed", 7, False)]


@pytest.mark.parametrize("content", [
    "<tool_use_error>InputValidationError: command is missing</tool_use_error>",
    "Command running in background with ID: b1",
])
def test_a_command_that_never_finished_is_neither_a_failure_nor_a_pass(tmp_path, capsys, content):
    path = write_session(tmp_path / "a.jsonl", [
        claude_line("user", "Start the server"),
        claude_line("assistant", [{"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": "serve"}}]),
        claude_line("user", [{"type": "tool_result", "tool_use_id": "t", "is_error": content.startswith("<"), "content": content}]),
    ])
    result = sessions(capsys, tmp_path / "out", path)
    assert outputs(tmp_path / "out")[1]["candidates"] == []
    assert result["stats"]["commands"] == {"passed": 0, "failed": 0, "no_exit_code": 1}


def test_stopping_the_agent_and_then_writing_is_a_correction(tmp_path, capsys):
    path = write_session(tmp_path / "a.jsonl", [
        claude_line("user", "Tidy the imports"),
        claude_line("assistant", [{"type": "text", "text": "Rewriting the module."}]),
        claude_line("user", [{"type": "text", "text": "[Request interrupted by user]"}]),
        claude_line("user", "Only the imports in one file please"),
    ])
    sessions(capsys, tmp_path / "out", path)
    log, review = outputs(tmp_path / "out")
    assert pick(review, "kind", "line", "why") == [("user_correction", 4, "the user stopped the agent, then wrote this")]
    assert [row["prompt"] for row in log] == ["Tidy the imports", "Only the imports in one file please"]


def test_a_message_typed_while_the_agent_works_is_read_from_its_attachment(tmp_path, capsys):
    def queued(prompt, **extra):
        return {"type": "attachment", "timestamp": "2026-12-01T00:00:00Z", "attachment": {"type": "queued_command", "commandMode": "prompt", "prompt": prompt, **extra}}
    path = write_session(tmp_path / "a.jsonl", [
        claude_line("user", "Rename the module"),
        claude_line("assistant", [{"type": "text", "text": "Renaming it now."}]),
        queued("No, leave the old name in place"),
        queued("From another agent", origin={"kind": "peer"}),
    ])
    sessions(capsys, tmp_path / "out", path)
    log, review = outputs(tmp_path / "out")
    assert [row["prompt"] for row in log] == ["Rename the module", "No, leave the old name in place"]
    assert pick(review, "kind", "line") == [("user_correction", 3)]


def test_a_slash_command_ends_the_turn_so_its_reply_is_not_taken_for_the_last_request(tmp_path, capsys):
    path = write_session(tmp_path / "a.jsonl", [
        claude_line("user", "Fix the footer"),
        claude_line("assistant", [{"type": "text", "text": "The footer is fixed."}]),
        claude_line("user", "<command-message>tidy</command-message>\n<command-name>/tidy</command-name>"),
        claude_line("assistant", [{"type": "text", "text": "Everything is tidy."}]),
    ])
    sessions(capsys, tmp_path / "out", path)
    assert [row["response"] for row in outputs(tmp_path / "out")[0]] == ["The footer is fixed."]


def test_refusing_a_tool_call_is_a_correction_and_keeps_what_the_user_said(tmp_path, capsys):
    refusal = ("The user doesn't want to proceed with this tool use. The tool use was rejected. "
               "To tell you how to proceed, the user said:\nKeep the old table")
    path = write_session(tmp_path / "a.jsonl", [
        claude_line("user", "Clean up the database"),
        claude_line("assistant", [{"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": "drop"}}]),
        claude_line("user", [{"type": "tool_result", "tool_use_id": "t", "is_error": True, "content": refusal}]),
    ])
    sessions(capsys, tmp_path / "out", path)
    review = outputs(tmp_path / "out")[1]
    assert pick(review, "kind", "line", "message") == [("user_correction", 3, "Keep the old table")]


@pytest.mark.parametrize("text", [
    "No, that's wrong.", "no that is the other file", "That's not what I asked for", "this is still broken",
    "You forgot the migration", "you didn’t run the tests", "I said two columns", "Still failing", "Wrong file",
    "it doesn't work", "Undo that", "stop, use the other branch",
])
def test_corrections_are_recognised(text):
    assert correction_signal(text)


@pytest.mark.parametrize("text", [
    "Now add a test", "No tests exist for the parser, add some", "Stop the server on port 3000", "Yes, go on",
    "Notes are missing from the export", "Is this still the right branch?", "Undo support would be nice in the editor",
    "I asked support and they said to upgrade", "No problem, thanks",
])
def test_ordinary_follow_ups_are_not_corrections(text):
    assert not correction_signal(text)


# ---- nothing is guessed


def test_unknown_lines_are_counted_and_located(both):
    result, _, review = both
    assert result["stats"]["unknown_lines"] == 3
    assert {(u["what"], u["count"], u["first"]["file"], u["first"]["line"]) for u in review["unknown_lines"]} == {
        ("line type 'hologram'", 1, CLAUDE, 19), ("not valid JSON", 1, CLAUDE, 20), ("line type 'event_msg/brand_new_event'", 1, CODEX, 22),
    }


def test_every_line_is_used_left_out_or_unknown(both):
    stats = both[0]["stats"]
    assert stats["lines"] == 58 == stats["lines_used"] + sum(stats["lines_left_out"].values()) + stats["unknown_lines"]


def test_a_file_in_neither_format_is_all_unknown_and_writes_nothing(tmp_path, capsys):
    path = write_session(tmp_path / "chat.jsonl", [{"role": "user", "text": "hello"}, {"role": "bot", "text": "hi"}])
    error = sessions(capsys, tmp_path / "out", path, code=1)["error"]
    assert "no requests found" in error and "2 of 2 lines were not understood" in error
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("make,message", [
    (lambda folder: folder / "nope.jsonl", "not found"),
    (lambda folder: (folder / "empty").mkdir() or folder / "empty", "no .jsonl files"),
])
def test_bad_inputs_are_readable_errors(tmp_path, capsys, make, message):
    assert main(["sessions", "--input", str(make(tmp_path)), "--out", str(tmp_path / "out")]) == 1
    assert message in capsys.readouterr().err


def test_work_done_by_subagents_and_other_programs_is_left_out_and_counted(tmp_path, capsys):
    root = tmp_path / "project"
    write_session(root / "s1.jsonl", [
        claude_line("user", "Check the links"),
        claude_line("user", "Written by a parent agent", isSidechain=True),
        claude_line("user", "A background job finished", origin={"kind": "task-notification"}),
        claude_line("assistant", [{"type": "text", "text": "All links work."}]),
    ])
    write_session(root / "s1" / "subagents" / "agent-1.jsonl", [claude_line("user", "Delegated work", isSidechain=True)])
    write_session(root / "rollout-child.jsonl", [
        {"timestamp": "t", "type": "session_meta", "payload": {"id": "x", "parent_thread_id": "y"}},
        {"timestamp": "t", "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Delegated too"}]}},
    ])
    result = sessions(capsys, tmp_path / "out", root)
    assert [row["prompt"] for row in outputs(tmp_path / "out")[0]] == ["Check the links"]
    assert result["stats"]["subagent_files_left_out"] == 2
    assert result["stats"]["lines_left_out"] == {"written by another program": 1, "subagent work": 1}


# ---- older Codex files, which hold exit codes only in the tool output


@pytest.mark.parametrize("output", [
    json.dumps({"output": "FAILED tests/test_a.py\n1 failed", "metadata": {"exit_code": 1, "duration_seconds": 0.4}}),
    "Exit code: 1\nWall time: 0.4 seconds\nOutput:\nExit code: 0\n1 failed",
    "Chunk ID: ab12\nWall time: 0.4 seconds\nProcess exited with code 1\nOutput:\n1 failed",
])
def test_exit_codes_in_older_codex_output_are_read_from_its_header(tmp_path, capsys, output):
    def row(**payload):
        return {"timestamp": "2026-12-01T00:00:00Z", "type": "response_item", "payload": payload}
    path = write_session(tmp_path / "rollout.jsonl", [
        {"timestamp": "2026-12-01T00:00:00Z", "type": "session_meta", "payload": {"id": "x"}},
        row(type="message", role="user", content=[{"type": "input_text", "text": "<environment_context>\n<cwd>/srv</cwd>\n</environment_context>"}]),
        row(type="message", role="user", content=[{"type": "input_text", "text": "Run the tests"}]),
        row(type="function_call", call_id="c", name="shell", arguments=json.dumps({"command": ["bash", "-lc", "pytest -q"]})),
        row(type="function_call_output", call_id="c", output=output),
        row(type="message", role="assistant", content=[{"type": "output_text", "text": "One test fails."}]),
    ])
    sessions(capsys, tmp_path / "out", path)
    log, review = outputs(tmp_path / "out")
    assert [(row["prompt"], row["response"]) for row in log] == [("Run the tests", "One test fails.")]
    assert pick(review, "kind", "line", "command", "exit_code", "last_line") == [("command_failed", 5, "pytest -q", 1, "1 failed")]


# ---- privacy


def test_personal_data_in_the_fixtures_is_scrubbed(both, tmp_path):
    result, log, review = both
    written = "".join(path.read_text(encoding="utf-8") for path in (tmp_path / "out").iterdir())
    for private in ("sam.rowe", "example.com", "555-0142", "/home/sam"):
        assert private not in written
    assert "~/shop/src/cart.py" in log[0]["prompt"]
    assert review["candidates"][0]["command"] == "pytest ~/shop/tests/test_cart.py"
    assert result["stats"]["redactions"]["EMAIL"] == 1 and result["stats"]["redactions"]["PHONE"] == 1


HOME = "C:" + "\\" + "Us" + "ers" + "\\"


def test_the_account_name_is_removed_wherever_it_appears(tmp_path, capsys):
    path = write_session(tmp_path / "a.jsonl", [
        claude_line("user", f"Ask Jo Marsh why {HOME}jomarsh\\app\\main.py and C--{'Us' + 'ers'}-jomarsh-app differ, jomarsh wrote both", cwd=f"{HOME}jomarsh\\app"),
        claude_line("assistant", [{"type": "text", "text": f"See \"{HOME.replace(chr(92), chr(92) * 2)}jomarsh\\\\app\"."}]),
    ])
    sessions(capsys, tmp_path / "out", path)
    log = outputs(tmp_path / "out")[0]
    assert "jomarsh" not in json.dumps(log).lower()
    assert "~\\app\\main.py" in log[0]["prompt"]


@pytest.mark.parametrize("secret,around", [
    ("sk-" + "a1B2" * 8, "curl -H 'x: {}' host"),
    ("ghp_" + "Z9y8" * 9, "git clone https://{}@github.example/x"),
    ("hunter2-long", "deploy --password {} --fast"),
    ("hunter2-long", "export DB_PASSWORD={} && run"),
    ("hunter2-long", '{{"api_key": "{}"}}'),
    ("abc123def456", "curl -H 'Authorization: Bearer {}'"),
    ("s3cretpw", "psql postgres://app:{}@db.example/main"),
    ("MIIEabc\nxyz", "-----BEGIN RSA " + "PRIVATE KEY-----\n{}\n-----END RSA " + "PRIVATE KEY-----"),
])
def test_secrets_are_scrubbed_from_requests_replies_commands_and_output(tmp_path, capsys, secret, around):
    text = around.format(secret)
    path = write_session(tmp_path / "a.jsonl", [
        claude_line("user", f"Please run {text}"),
        claude_line("assistant", [{"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": text}}]),
        claude_line("user", [{"type": "tool_result", "tool_use_id": "t", "is_error": True, "content": f"Exit code 1\n{text}"}]),
        claude_line("assistant", [{"type": "text", "text": f"I ran {text}"}]),
        claude_line("user", f"No, use {text}"),
    ])
    result = sessions(capsys, tmp_path / "out", path)
    log, review = outputs(tmp_path / "out")
    assert len(log) == 2 and len(review["candidates"]) == 2
    written = "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "out").iterdir())
    for piece in secret.split("\n"):
        assert piece not in written
    assert result["stats"]["redactions"]["SECRET"] >= 4


@pytest.mark.parametrize("text", [
    "GET /users/42/orders returns 500", "Set max_tokens: 256 and stop on tokens=0", "The default is password: null",
    "deploy ALL=(ALL) NOPASSWD: ALL", "curl -H 'Authorization: Bearer $API_TOKEN' host", "export API_KEY=$(cat key)",
    "Run test_parser_handles_nested_quotes_and_escapes", "Commit 3f2a9c1e5b7d4a6f8c0e2b4d6f8a0c2e4b6d8f0a",
])
def test_ordinary_coding_text_is_not_taken_for_personal_data(tmp_path, capsys, text):
    sessions(capsys, tmp_path / "out", write_session(tmp_path / "a.jsonl", [claude_line("user", text, cwd="/home/sam/shop")]))
    assert outputs(tmp_path / "out")[0][0]["prompt"] == text


def test_half_an_emoji_in_a_session_does_not_stop_the_export(tmp_path, capsys):
    path = write_session(tmp_path / "a.jsonl", [claude_line("user", "Fix the icon \ud83d")])
    sessions(capsys, tmp_path / "out", path)
    assert load_logs([tmp_path / "out" / "agent_log.jsonl"])[0][0].prompt == "Fix the icon ?"


# ---- from session files to a gate decision


def test_sessions_mine_run_and_gate_work_end_to_end(tmp_path, capsys, monkeypatch):
    import evals_from_logs.cli as cli

    out = tmp_path / "out"
    assert main(["sessions", "--input", str(FIXTURES), "--out", str(out)]) == 0
    text = capsys.readouterr().out
    assert "requests written:" in text and "not understood:" in text and "agent_log.jsonl" in text
    assert main(["mine", "--input", str(out / "agent_log.jsonl"), "--out", str(out / "suite"), "--json"]) == 0
    mined = json.loads(capsys.readouterr().out)
    counted = mined["stats"]["tests"] - mined["stats"]["tests_held_back"]
    assert counted > 0
    replies = {row["prompt"]: row["response"] for row in outputs(out)[0]}

    class Logged:
        name = "logged"

        def complete(self, prompt):
            return replies[prompt]

    real = cli.get_model
    monkeypatch.setattr(cli, "get_model", lambda name, **settings: Logged() if name == "llm" else real(name, **settings))
    for model, name in (("llm", "before"), ("mock-refuse", "after")):
        assert main(["run", "--suite", mined["suite_path"], "--model", model, "--out", str(out / f"{name}.json")]) == 0
    results = json.loads((out / "before.json").read_text(encoding="utf-8"))["results"]
    assert len(results) == counted and all(row["passed"] for row in results)
    before, after, must_pass = str(out / "before.json"), str(out / "after.json"), out / "critical.txt"
    must_pass.write_text(results[0]["id"] + "\n", encoding="utf-8")
    assert main(["gate", "--baseline", before, "--current", before, "--must-pass", str(must_pass)]) == 0
    assert main(["gate", "--baseline", before, "--current", after, "--must-pass", str(must_pass)]) == 1
