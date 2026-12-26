"""Read coding-agent session files. Write the log `mine` accepts, and a list of failures to check.

Two formats, both JSONL: Claude Code sessions (~/.claude/projects) and Codex rollouts
(~/.codex/sessions). Neither is a published format, so a line this module does not know
is counted and located in the output, and nothing is inferred from it.

A failure is read from what was recorded, never from what the agent said about it: a
command's exit code, or a message in which the user corrects the agent. Those are
candidates for a person to check. A failing test run is often a normal step.
"""

from __future__ import annotations

import json
import os
import re
import shlex
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from .errors import InputError
from .pii import hide_home, home_names, scrub_text

LOG_FILE = "agent_log.jsonl"
REVIEW_FILE = "failure_candidates.json"
MAX_EXCERPT = 300
# Only the last line of a failed command's output is kept, so only its end is read.
MAX_OUTPUT = 20_000

SHELL_TOOLS = {"Bash", "PowerShell"}
CODEX_SHELL_TOOLS = {"shell", "shell_command", "exec_command", "local_shell", "container.exec"}

BOOKKEEPING = "bookkeeping"
REASONING = "hidden reasoning"
HARNESS = "added by the harness"
PROGRAM = "written by another program"
SUBAGENT = "subagent work"
COPY = "copy of another line"
BLANK = "blank line"

CLAUDE_BOOKKEEPING = frozenset(
    """agent-name ai-title api-request api-request-blob api-request-route api-request-shape atis-latch
    attachment bridge-session call-started cost-state custom-title data-flow-incomplete data-flow-records
    derived-from file-history-delta file-history-snapshot fork-context-ref last-prompt mode permission-mode
    pr-link progress queue-operation session-owner summary system tools-used""".split()
)
CLAUDE_PARTS = {"text", "tool_use", "tool_result", "thinking", "redacted_thinking", "image", "document"}
CODEX_LEFT_OUT = {
    **dict.fromkeys(
        """compacted event_msg/raw_response_completed event_msg/task_complete event_msg/task_started
        event_msg/thread_settings_applied event_msg/token_count inter_agent_communication_metadata
        response_item/additional_tools response_item/compaction response_item/configuration_update
        token_usage_record turn_context world_state""".split(), BOOKKEEPING),
    "response_item/reasoning": REASONING,
    "event_msg/agent_reasoning": REASONING,
    "event_msg/agent_message": COPY,
    "response_item/agent_message": PROGRAM,
}
# `item_completed` repeats these from other lines. Only its commands and user messages are read.
CODEX_COPIES = {
    "AgentMessage", "CollabAgentToolCall", "Extension", "FileChange", "ImageView", "McpToolCall", "Reasoning", "SubAgentActivity", "WebSearch",
}

# Text a harness puts in the user's turn: a block in one of its own tags, or a whole message that is one hyphenated tag.
HARNESS_BLOCK = re.compile(
    r"<(system-reminder|environment_context|user_instructions|permissions instructions|local-command-\w+|command-\w+"
    r"|bash-(?:input|stdout|stderr)|ide_\w+|task-notification|turn_aborted|subagent_notification|INSTRUCTIONS)\b[^>]*>.*?</\1>",
    re.S,
)
HARNESS_WHOLE = re.compile(r"\s*(?:# AGENTS\.md instructions\b.*|<([a-z]+(?:[_-][a-z]+)+)\b[^>]*>.*</\1>\s*)", re.S)
# How a program says that it wrote this turn, such as "[T3 Code: the agent in T3 thread ... sent this message, not the user.]"
NOT_THE_USER = re.compile(
    r"\s*\[(?:SYSTEM NOTIFICATION - NOT USER INPUT|[\w .-]{1,40}: [^\n]{0,400}?, not (?:from )?the user\b[^\]\n]{0,100})\]"
)
# How T3 Code opens the parts of an earlier conversation that it hands to a new one.
EARLIER_TALK = re.compile(r"\s*(?:\[Historical (?:user|assistant|tool)\b|Context handoff \(\w{1,40}\):)")
STOPPED = "[Request interrupted by user"
REFUSED = "The user doesn't want to "
UNFINISHED = re.compile(r"Command (?:running in|did not complete|was (?:manually )?(?:moved|backgrounded))")

# How a message opens when it rejects the last answer. English only. A list of wordings, not a reading of the message.
CORRECTION = re.compile(
    r"""\W*(?:
    no\b(?=\s*(?:[,.!:;\u2014-](?!\w)|$|(?:that|it|you|i|this|not|use|the\s+other)\b)) | nope\b | wrong\b | incorrect\b
    | (?:that|this|it)(?:['\u2019]s|\s+is|\s+was)\s+(?:(?:still|just|also|completely)\s+)?(?:not\b|wrong|incorrect|broken|failing)
    | (?:that|this|it)\s+(?:still\s+)?(?:isn|wasn|doesn|didn)['\u2019]?t\b
    | you\s+(?:didn['\u2019]?t|did\s+not|forgot|missed|broke|ignored|skipped|misunderstood|misread|were\s+supposed\s+to)\b
    | i\s+(?:said|told\s+you|asked\s+(?:you|for)|already\s+(?:said|told|asked)|(?:didn['\u2019]?t|did\s+not)\s+(?:ask|want|say))\b
    | not\s+what\s+i\b
    | still\s+(?:not|broken|wrong|fail\w*|the\s+same|getting|doesn['\u2019]?t)\b
    | (?:undo|revert)\s+(?:that|this|it|your|the\s+last)\b
    | stop\b(?=\s*(?:[,.!]|$|that\b|doing\b))
    )""",
    re.I | re.X,
)


def correction_signal(text: str) -> bool:
    """Whether a message opens like a correction of the previous answer."""
    return bool(CORRECTION.match(text))


@dataclass(frozen=True)
class Event:
    """One thing that happened, with the line it came from."""

    line: int
    kind: str  # request, other_request, reply, call, command, stopped, refused
    text: str = ""
    ts: str = ""
    group: str = ""  # replies with the same group are parts of one message
    exit_code: int | None = None  # None: the file does not say how the command ended
    output: str = ""
    call: str = ""  # the id of the tool call that ran this command
    called_at: int = 0  # the line of that call. A new request can arrive before the command ends
    began: float | None = None  # when the command started, in seconds, for files that do not link it to its call


@dataclass
class Session:
    """What one file holds. Every line is used, left out for a stated reason, or unknown."""

    file: str
    source: str = ""
    lines: int = 0
    subagent: bool = False
    names: set[str] = field(default_factory=set)
    events: list[Event] = field(default_factory=list)
    left_out: Counter[str] = field(default_factory=Counter)
    unknown: dict[int, str] = field(default_factory=dict)


def _parts(content: object) -> list[dict]:
    """Message content as a list of parts. A plain string is one text part."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if isinstance(content, list) and all(isinstance(part, dict) for part in content):
        return content
    raise ValueError("message without readable content")


def _text(content: object) -> str:
    return "\n".join(part["text"] for part in _parts(content) if isinstance(part.get("text"), str))


def _without_earlier_talk(content: object) -> list[dict]:
    return [part for part in _parts(content) if not (isinstance(part.get("text"), str) and EARLIER_TALK.match(part["text"]))]


def _own_words(text: str) -> str:
    """The message without what the harness added to it. Empty when nothing else is left."""
    return "" if HARNESS_WHOLE.fullmatch(text) else HARNESS_BLOCK.sub("", text).strip()


def _output_end(text: str) -> str:
    """The end of a long output, from a word break: half a secret no longer looks like one."""
    return text if len(text) <= MAX_OUTPUT else "".join(re.split(r"\s", text[-MAX_OUTPUT:], maxsplit=1)[1:])


class _Reader:
    """Turns the lines of one file into events. One method per format."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.calls: dict[str, str] = {}  # call id to command line
        self.called_at: dict[str, int] = {}  # call id to the line of the call
        # Codex files can record a request up to three times and a command twice. The plain copy is the last choice.
        self.requests: dict[str, list[Event]] = {"event": [], "item": [], "plain": []}
        self.commands: dict[str, list[Event]] = {"structured": [], "plain": []}
        self.saw_meta = False

    def add(self, line: int, kind: str, **fields) -> None:
        self.session.events.append(Event(line, kind, **fields))

    def claude(self, line: int, row: dict) -> str | None:
        """Read one line. Returns why it was left out, or None when it was used."""
        kind = row.get("type")
        ts = row.get("timestamp") if isinstance(row.get("timestamp"), str) else ""
        if row.get("isSidechain"):
            return SUBAGENT
        if kind == "attachment":  # a message typed while the agent was working arrives as one of these
            queued = row.get("attachment")
            if not isinstance(queued, dict) or queued.get("type") != "queued_command" or queued.get("commandMode") != "prompt":
                return BOOKKEEPING
            row = {**queued, "message": {"content": queued.get("prompt")}}
            kind = "user"
        if kind not in ("user", "assistant"):
            if kind in CLAUDE_BOOKKEEPING:
                return BOOKKEEPING
            raise ValueError(f"line type {kind!r}")
        self.session.source = self.session.source or "claude-code"
        self.session.names |= home_names(row.get("cwd"))
        message = row.get("message")
        parts = _parts(message.get("content") if isinstance(message, dict) else None)
        if strange := {str(part.get("type")) for part in parts} - CLAUDE_PARTS:
            raise ValueError(f"{kind} message part {min(strange)!r}")
        if kind == "assistant":
            return self._claude_reply(line, row, message, parts, ts)
        results = [part for part in parts if part["type"] == "tool_result"]
        for part in results:
            self._claude_result(line, row, part, ts)
        text = "\n".join(part["text"] for part in _without_earlier_talk(parts) if part["type"] == "text" and isinstance(part.get("text"), str))
        if text.startswith(STOPPED):
            self.add(line, "stopped")
            return None
        if results and not text:
            return None
        if row.get("isMeta") or row.get("isCompactSummary"):
            return HARNESS
        origin = row.get("origin")
        writer = origin.get("kind") if isinstance(origin, dict) else None
        if writer not in (None, "human"):
            if writer != "task-notification":  # a finished background job belongs to the request that started it
                self.add(line, "other_request", ts=ts)
            return PROGRAM
        if NOT_THE_USER.match(text):
            return self._not_the_user(line, text, ts)
        if own := _own_words(text):
            self.add(line, "request", text=own, ts=ts)
            return None
        if "<command-name>" in text:  # a slash command starts new work, but its text is not a request
            self.add(line, "other_request", ts=ts)
        return None if results else HARNESS

    def _not_the_user(self, line: int, text: str, ts: str) -> str:
        if "<task-notification" not in text:
            self.add(line, "other_request", ts=ts)  # the replies that follow answer this, not the last request
        return PROGRAM

    def _claude_reply(self, line: int, row: dict, message: dict, parts: list[dict], ts: str) -> str | None:
        if row.get("isApiErrorMessage"):
            return HARNESS
        used = False
        for part in parts:
            if part["type"] == "text" and isinstance(part.get("text"), str):
                self.add(line, "reply", text=part["text"], group=str(message.get("id") or line))
                used = True
            elif part["type"] == "tool_use":
                self.add(line, "call")
                used = True
                given = part.get("input")
                command = given.get("command") if isinstance(given, dict) else None
                if part.get("name") in SHELL_TOOLS and isinstance(command, str):
                    self.calls[str(part.get("id"))] = command
                    self.called_at[str(part.get("id"))] = line
        return None if used else REASONING

    def _claude_result(self, line: int, row: dict, part: dict, ts: str) -> None:
        text = _text(part["content"]) if part.get("content") else ""
        if part.get("is_error") and text.startswith(REFUSED):
            self.add(line, "refused", text=text.partition("the user said:\n")[2])
            return
        call = str(part.get("tool_use_id"))
        command = self.calls.pop(call, None)
        if command is None:
            return
        details = row.get("toolUseResult")
        header = re.match(r"Exit code (\d+)\s*", text)
        code: int | None = 0
        if part.get("is_error"):
            code = int(header[1]) if header else None
        elif UNFINISHED.match(text) or (isinstance(details, dict) and details.get("backgroundTaskId")):
            code = None
        self.add(line, "command", text=command, ts=ts, exit_code=code, called_at=self.called_at.get(call, 0), output=_output_end(text[header.end():]) if code and header else "")

    def codex(self, line: int, row: dict) -> str | None:
        """Read one line. Returns why it was left out, or None when it was used."""
        payload = row["payload"]
        kind, part = row.get("type"), payload.get("type")
        ts = row.get("timestamp") if isinstance(row.get("timestamp"), str) else ""
        key = f"{kind}/{part}" if kind in ("response_item", "event_msg") else str(kind)
        self.session.source = self.session.source or "codex"
        if key == "session_meta":
            self.session.names |= home_names(payload.get("cwd"))
            if not self.saw_meta:  # a subagent's file repeats its parent's header after its own
                self.saw_meta = True
                self.session.subagent = bool(
                    payload.get("parent_thread_id") or isinstance(payload.get("source"), dict)
                    or payload.get("thread_source") in ("subagent", "guardian_review")
                )
            return BOOKKEEPING
        if key in CODEX_LEFT_OUT:
            return CODEX_LEFT_OUT[key]
        if key == "response_item/message":
            return self._codex_message(line, payload, ts)
        if key == "event_msg/user_message":
            return self._codex_request(line, payload.get("message"), ts, "event")
        if key == "event_msg/item_completed":
            return self._codex_item(line, payload.get("item"), ts, payload.get("started_at_ms"))
        if key == "event_msg/exec_command_end":
            return self._codex_command(line, payload, ts)
        if key == "event_msg/turn_aborted":
            if payload.get("reason") == "interrupted":
                self.add(line, "stopped")
                return None
            return BOOKKEEPING
        if key in ("response_item/function_call", "response_item/custom_tool_call", "response_item/local_shell_call", "response_item/web_search_call"):
            self.add(line, "call")
            call = str(payload.get("call_id") or "")
            self.called_at[call] = line
            self.calls.pop(call, None)
            if payload.get("name") in CODEX_SHELL_TOOLS:
                self.calls[call] = _codex_arguments(payload.get("arguments"))
            return None
        if key in ("response_item/function_call_output", "response_item/custom_tool_call_output"):
            call = str(payload.get("call_id") or "")
            command = self.calls.get(call)
            if command:
                code, output = _codex_header(payload.get("output"))
                self.commands["plain"].append(Event(line, "command", command, ts, exit_code=code, output=_output_end(output) if code else "",
                                                    call=call or f"line {self.called_at.get(call, 0)}", called_at=self.called_at.get(call, 0)))
                if not call and code is not None:  # the next output without an id is another call's
                    del self.calls[call]
            return None
        raise ValueError(f"line type {key!r}")

    def _codex_message(self, line: int, payload: dict, ts: str) -> str | None:
        role = payload.get("role")
        if role == "user":
            return self._codex_request(line, payload.get("content"), ts, "plain")
        if role == "assistant":
            if payload.get("phase") == "commentary":
                return BOOKKEEPING
            self.add(line, "reply", text=_text(payload.get("content")), group=str(line))
            return None
        if role in ("developer", "system"):
            return HARNESS
        raise ValueError(f"message role {role!r}")

    def _codex_request(self, line: int, content: object, ts: str, form: str) -> str | None:
        text = _text(_without_earlier_talk(content))
        if NOT_THE_USER.match(text):
            return self._not_the_user(line, text, ts)
        own = _own_words(text)
        if not own:
            return HARNESS
        self.requests[form].append(Event(line, "request", own, ts))
        return None

    def _codex_item(self, line: int, item: object, ts: str, started_ms: object) -> str | None:
        kind = item.get("type") if isinstance(item, dict) else None
        if kind == "UserMessage":
            return self._codex_request(line, item.get("content"), ts, "item")
        if kind == "CommandExecution":
            return self._codex_command(line, item, ts, started_ms / 1000 if type(started_ms) in (int, float) else None)
        if kind in CODEX_COPIES:
            return COPY
        raise ValueError(f"item type {kind!r}")

    def _codex_command(self, line: int, item: dict, ts: str, began: float | None = None) -> None:
        code = item.get("exit_code")
        code = code if type(code) is int and item.get("status") != "declined" else None
        output, call = item.get("aggregated_output"), str(item.get("call_id") or item.get("id") or "")
        self.commands["structured"].append(Event(
            line, "command", _command_line(item.get("command")), ts, exit_code=code,
            output=_output_end(output) if code and isinstance(output, str) else "", call=call, called_at=self.called_at.get(call, 0), began=began,
        ))

    def finish(self) -> None:
        """Keep one copy of each request and command. A file can start in the older format and go on in the newer one."""
        kept = self._requests_once() + self._commands_once()
        if copies := sum(map(len, [*self.requests.values(), *self.commands.values()])) - len(kept):
            self.session.left_out[COPY] += copies
        self.session.events = sorted(self.session.events + kept, key=lambda event: event.line)

    def _requests_once(self) -> list[Event]:
        """Copies of a request have the same words and nothing between them. Asked twice in a row, it is there
        twice in the same form, so the form that holds it most often is the one to keep."""
        kept: list[Event] = []
        copies: dict[str, list[Event]] = {}
        words = None
        steps = [(event, "") for event in self.session.events] + [(event, form) for form in self.requests for event in self.requests[form]]
        for event, form in sorted(steps, key=lambda step: step[0].line):
            if not form or _flat(event.text) != words:
                kept += max(copies.values(), key=len, default=[])
                copies = {name: [] for name in self.requests}
                words = _flat(event.text) if form else None
            if form:
                copies[form].append(event)
        return kept + max(copies.values(), key=len, default=[])

    def _commands_once(self) -> list[Event]:
        """A command and its copies name the same call. One of them counts, and rather one that has an exit code.
        With another id it counts as another command: a second run can look just like the first, and a failure
        must not be lost."""
        copies: dict[object, list[Event]] = {}
        for event in self.commands["structured"] + self.commands["plain"]:
            copies.setdefault(event.call or event.line, []).append(event)
        return [
            # Any copy can be the one that says when the command was started.
            replace(next((event for event in same if event.exit_code is not None), same[0]),
                    called_at=next((event.called_at for event in same if event.called_at), 0),
                    began=next((event.began for event in same if event.began is not None), None))
            for same in copies.values()
        ]


def _flat(text: str) -> str:
    return " ".join(text.split())


_QUOTED = re.compile(r"""(?<!\S)(['"])([\w@%+=:,./\\ -]*)\1(?!\S)""", re.ASCII)


def _same_command(text: str) -> str:
    """What two runs of one command have in common. Quotes around a whole argument can be left out or be of the other
    kind, but the spaces inside an argument can make it another command."""
    return _QUOTED.sub(lambda found: f"'{found[2]}'" if " " in found[2] or not found[2] else found[2], text.strip())


def _command_line(command: object) -> str:
    """The command a person would recognise: ["bash", "-lc", "pytest"] is "pytest"."""
    if isinstance(command, list) and all(isinstance(word, str) for word in command):
        wrapped = len(command) > 2 and command[-2].lower() in {"-c", "-lc", "-command", "/c"}
        return command[-1] if wrapped else shlex.join(command)  # with quotes, so two words are not taken for one
    return command if isinstance(command, str) else ""


def _codex_arguments(arguments: object) -> str:
    try:
        given = json.loads(arguments) if isinstance(arguments, str) else {}
    except ValueError:
        return ""
    return _command_line(given.get("command", given.get("cmd"))) if isinstance(given, dict) else ""


def _codex_header(output: object) -> tuple[int | None, str]:
    """Exit code and output of an older shell call. The code is read from the header only,
    because the command itself can print anything."""
    text = output if isinstance(output, str) else _text(output or "")
    try:
        whole = json.loads(text)
    except (ValueError, RecursionError):
        whole = None
    if isinstance(whole, dict) and isinstance(whole.get("metadata"), dict):
        code = whole["metadata"].get("exit_code")
        return (code if type(code) is int else None), str(whole.get("output", ""))
    header, _, rest = text.partition("Output:\n")
    found = re.search(r"^(?:Exit code:|Process exited with code) (-?\d+)\s*$", header, re.M)
    return (int(found[1]) if found else None), rest


def read_session(path: Path, label: str) -> Session:
    """Read one file, a line at a time."""
    session = Session(label)
    reader = _Reader(session)
    try:
        with path.open("rb") as file:
            for number, raw in enumerate(file, 1):
                session.lines += 1
                if not raw.strip():
                    session.left_out[BLANK] += 1
                    continue
                so_far = len(session.events)
                try:
                    row = json.loads(raw)
                except (ValueError, RecursionError):
                    session.unknown[number] = "not valid JSON"
                    continue
                try:
                    if not isinstance(row, dict):
                        raise ValueError("not a JSON object")
                    reason = reader.codex(number, row) if isinstance(row.get("payload"), dict) else reader.claude(number, row)
                except (ValueError, TypeError, KeyError, AttributeError) as exc:
                    del session.events[so_far:]  # a line is used whole or not at all
                    session.unknown[number] = str(exc) if type(exc) is ValueError else "a field of an unexpected type"
                else:
                    if reason:
                        session.left_out[reason] += 1
    except OSError as exc:
        raise InputError(f"cannot read {path}: {exc.strerror or exc}") from None
    reader.finish()
    return session


class _Scrubber:
    """The shared scrub, plus the account name found in this session's home folder."""

    def __init__(self, names: set[str], totals: Counter[str]) -> None:
        self.names, self.totals = names, totals

    def __call__(self, text: str) -> str:
        text = text.encode("utf-8", "replace").decode("utf-8")  # half an emoji cannot be saved
        text, counts = scrub_text(text)
        text, hidden = hide_home(text, self.names)
        self.totals.update(counts)
        self.totals.update(hidden)
        return text

    def short(self, text: str) -> str:
        """Scrub first, then cut at a word break."""
        return self._cut(" ".join(self(text).split()))

    def command(self, text: str) -> str:
        """Like `short`, with the spaces as they were typed. Inside an argument they can make it another command."""
        return self._cut(" ".join(line.strip() for line in self(text).splitlines()).strip())

    @staticmethod
    def _cut(flat: str) -> str:
        return flat if len(flat) <= MAX_EXCERPT else flat[:MAX_EXCERPT + 1].rpartition(" ")[0] + " ..."

    def last_line(self, output: str) -> str:
        lines = [line for line in self(output).split("\n") if line.strip()]
        return self.short(lines[-1]) if lines else ""


# The names both programs give their files. The id in one would otherwise be taken for a key or a phone number.
_USUAL_NAME = re.compile(r"(?:rollout-\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d-)?[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\.jsonl", re.I)


def _file_label(name: str, scrub: _Scrubber, taken: set[str]) -> str:
    """The name both files use for a session file. Two names that are equal once scrubbed get a number."""
    folder, slash, file = name.rpartition("/")
    label = scrubbed = scrub(folder + slash) + file if _USUAL_NAME.fullmatch(file) else scrub(name)
    number = 1
    while label in taken:
        number += 1
        label = f"{scrubbed} ({number})"
    taken.add(label)
    return label


def _seconds(ts: str) -> float | None:
    try:
        return datetime.fromisoformat(ts).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def turns(session: Session, scrub: _Scrubber) -> tuple[list[dict], list[dict], Counter[str]]:
    """The requests with their final replies, the failure candidates, and how commands ended."""
    records: list[dict] = []
    candidates: list[dict] = []
    commands: Counter[str] = Counter(passed=0, failed=0, no_exit_code=0)
    turn: dict | None = None
    group = ""
    stopped = False
    corrected: dict | None = None  # one candidate per corrected turn
    failing: dict[str, dict] = {}  # command to its candidate, until the command passes
    asker: dict[int, dict | None] = {}  # line of a tool call to the turn it was made in
    begun: list[tuple[float, dict | None]] = []  # when each turn started

    def owner(event: Event) -> dict | None:
        """The turn a command was started in. A new request can arrive before the command ends."""
        if event.called_at in asker:
            return asker[event.called_at]
        if event.began is not None:
            return next((its for start, its in reversed(begun) if start <= event.began), turn)
        return turn

    def correct(event: Event, why: str) -> None:
        nonlocal corrected
        if turn is None:
            return
        if corrected is None:
            corrected = {"kind": "user_correction", "file": session.file, "line": event.line, "record": turn["id"], "why": why, "message": ""}
            candidates.append(corrected)
        corrected["message"] = corrected["message"] or scrub.short(event.text)

    for event in session.events:
        if event.kind in ("request", "other_request"):
            if event.kind == "request":
                if stopped:
                    correct(event, "the user stopped the agent, then wrote this")
                elif correction_signal(event.text):
                    correct(event, "the message opens like a correction")
            turn, corrected, stopped = None, None, False
            if event.kind == "request":
                ts = event.ts if re.fullmatch(r"[0-9TZ:.+-]{1,40}", event.ts) else ""
                turn = {"id": f"{session.file}:{event.line}", "ts": ts, "source": session.source, "prompt": scrub(event.text), "response": ""}
                records.append(turn)
            if (start := _seconds(event.ts)) is not None:
                begun.append((start, turn))
        elif event.kind == "stopped":
            stopped = turn is not None
        elif event.kind == "refused":
            correct(event, "the user refused a tool call")
        elif event.kind == "call":
            asker[event.line] = turn
            if turn:
                turn["response"] = ""  # text before a tool call is a progress note, not the final reply
        elif event.kind == "reply" and turn:
            joined = turn["response"] and event.group == group
            turn["response"] = f"{turn['response']}\n\n{event.text}" if joined else event.text
            group = event.group
        elif event.kind == "command":
            key = _same_command(event.text)
            if event.exit_code is None:
                commands["no_exit_code"] += 1
            elif event.exit_code == 0:
                commands["passed"] += 1
                if key in failing:
                    failing.pop(key)["passed_later"] = True
            else:
                commands["failed"] += 1
                source = owner(event)
                attempt = {
                    "line": event.line, "record": source["id"] if source else None,
                    "exit_code": event.exit_code, "last_line": scrub.last_line(event.output),
                }
                if key in failing:
                    failing[key]["kind"] = "repeated_failure"
                    failing[key]["attempts"].append(attempt)
                else:
                    failing[key] = {
                        "kind": "command_failed", "file": session.file, "line": event.line, "record": attempt["record"],
                        "command": scrub.command(event.text), "passed_later": False, "attempts": [attempt],
                    }
                    candidates.append(failing[key])
    for record in records:
        record["response"] = scrub(record["response"])
    return records, sorted(candidates, key=lambda candidate: candidate["line"]), commands


def session_files(inputs: list[str]) -> tuple[dict[str, Path], int]:
    """The files to read, by the name the output uses for them, and how many subagent files a folder holds."""
    files: dict[str, Path] = {}
    seen: set[str] = set()
    subagents = 0

    def take(path: Path, name: str) -> None:
        real = os.path.normcase(os.path.realpath(path))
        if real in seen:
            return
        seen.add(real)
        label = hide_home(name, set())[0]
        if label in files:
            raise InputError(f"two different input files are both called {label}. Read them in separate runs, so each source line has one name.")
        files[label] = path

    for given in inputs:
        root = Path(given).expanduser()
        if root.is_dir():
            found = sorted(root.rglob("*.jsonl"))
            if not found:
                raise InputError(f"no .jsonl files in {root}")
            for path in found:
                inside = path.relative_to(root)
                if "subagents" in inside.parts:
                    subagents += 1
                else:
                    take(path, inside.as_posix())
        elif root.exists():
            take(root, root.name)
        else:
            raise InputError(f"input not found: {root}")
    return files, subagents


def _unknown_kinds(sessions: list[Session]) -> list[dict]:
    kinds: dict[str, dict] = {}
    for session in sessions:
        scrub = _Scrubber(session.names, Counter())
        for line, what in session.unknown.items():
            kind = kinds.setdefault(scrub.short(what), {"what": scrub.short(what), "count": 0, "first": {"file": session.file, "line": line}})
            kind["count"] += 1
    return sorted(kinds.values(), key=lambda kind: (-kind["count"], kind["what"]))


def _all(files: dict[str, Path]) -> Iterator[Session]:
    for label, path in files.items():
        yield read_session(path, label)


def collect_sessions(files: dict[str, Path], subagent_files: int = 0) -> tuple[list[dict], dict]:
    """Return the log records and the review list. Everything in both has been scrubbed."""
    redactions: Counter[str] = Counter()
    records: list[dict] = []
    candidates: list[dict] = []
    commands: Counter[str] = Counter()
    left_out: Counter[str] = Counter()
    sessions = []
    labels: set[str] = set()
    for session in _all(files):
        if session.subagent:
            subagent_files += 1
            continue
        scrub = _Scrubber(session.names, redactions)
        session.file = _file_label(session.file, scrub, labels)
        found, failures, ended = turns(session, scrub)
        records += found
        candidates += failures
        commands.update(ended)
        left_out.update(session.left_out)
        session.events = []  # the text is not needed again, and sessions can be large
        sessions.append(session)
    lines = sum(session.lines for session in sessions)
    unknown = sum(len(session.unknown) for session in sessions)
    if not records:
        reasons = "".join(f", {count} {reason}" for reason, count in left_out.most_common())
        raise InputError(
            f"no requests found in {len(files)} files: {unknown} of {lines} lines were not understood{reasons}, "
            f"and {subagent_files} subagent files were left out. Expected Claude Code or Codex session files."
        )
    kinds = Counter(candidate["kind"] for candidate in candidates)
    stats = {
        "files": dict(sorted(Counter(session.source or "unknown" for session in sessions).items())),
        "subagent_files_left_out": subagent_files,
        "lines": lines,
        "lines_used": lines - unknown - left_out.total(),
        "lines_left_out": dict(sorted(left_out.items())),
        "unknown_lines": unknown,
        "requests": len(records),
        "requests_without_reply": sum(1 for record in records if not record["response"].strip()),
        "commands": {key: commands[key] for key in ("passed", "failed", "no_exit_code")},
        "candidates": {kind: kinds[kind] for kind in ("command_failed", "repeated_failure", "user_correction")},
        "redactions": dict(sorted(redactions.items())),
    }
    review = {
        "stage": "sessions",
        "note": "Candidates for a person to check, not verdicts. `line` is the line in the session file, and `record` is the id of "
                "the request in the log and, as source_record_id, in the suite. Scrubbed by patterns, which miss bare names. Read before sharing.",
        "candidates": candidates,
        "unknown_lines": _unknown_kinds(sessions),
        "stats": stats,
    }
    return records, review
