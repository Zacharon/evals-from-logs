"""What a run records, and how it behaves when the model fails or the run is cut short."""

import copy
import hashlib
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from evals_from_logs import runs
from evals_from_logs.cli import main
from evals_from_logs.errors import EvalsError, InputError, ModelError, TransientModelError
from evals_from_logs.models import MockEcho, Reply, get_model
from evals_from_logs.rubrics import GRADING_VERSION, PLEASANTRY, grade
from evals_from_logs.runs import dump_run, suite_fingerprint
from evals_from_logs.suite import live_tests, load_suite, run_suite

ROOT = Path(__file__).resolve().parent.parent


def suite_of(count: int) -> dict:
    return {"schema_version": 1, "suite": "s", "tests": [
        {"id": f"t{i}", "prompt": f"question {i}", "rubric": {"required_behaviour": "answer", "must_mention": {"terms": ["tea"], "min_match": 1}}}
        for i in range(count)
    ]}


class Scripted:
    """Replies "tea", except where told to raise. Remembers every prompt it was asked."""

    name = "scripted"

    def __init__(self, failures=None, setting="a"):
        self.failures = failures or {}
        self.asked = []
        self.setting = setting

    def settings(self):
        return {"model": self.setting}

    def ask(self, prompt):
        self.asked.append(prompt)
        queue = self.failures.get(prompt)
        if queue:
            raise queue.pop(0)
        return Reply("tea", latency_ms=100.0 * len(self.asked), prompt_tokens=10, output_tokens=5, stopped="stop")


def no_wait(seconds):
    pass


# ---- what is recorded


def test_a_run_records_latency_tokens_settings_and_totals():
    result = run_suite(suite_of(20), Scripted())
    assert result["results"][0] == {
        "id": "t0", "response": "tea", "latency_ms": 100.0, "prompt_tokens": 10, "output_tokens": 5, "stopped": "stop",
        "passed": True, "checks": result["results"][0]["checks"],
    }
    assert result["settings"] == {"model": "a"}
    assert result["usage"]["latency_ms"] == {"p50": 1000.0, "p95": 1900.0, "total": 21000.0, "tests": 20}
    assert result["usage"]["output_tokens"]["total"] == 100
    assert result["usage"]["cut_off_at_token_limit"] == 0
    assert result["suite_fingerprint"] == suite_fingerprint(suite_of(20)["tests"])
    assert result["grading_version"] == GRADING_VERSION


def test_mock_runs_hold_no_times_so_stored_reports_do_not_change():
    result = run_suite(suite_of(2), MockEcho())
    assert result == run_suite(suite_of(2), MockEcho())
    assert "usage" not in result and "started_utc" not in result


def test_fingerprint_follows_prompts_and_graded_rubric_fields_only():
    tests = suite_of(3)["tests"]
    base = suite_fingerprint(tests)
    ignored = copy.deepcopy(tests)
    ignored[0].update(weight=0.9, review_status="accept")
    ignored[0]["rubric"]["notes"] = ["checked"]
    assert suite_fingerprint(ignored) == suite_fingerprint(tests[::-1]) == base
    for change in (
        lambda t: t.update(prompt="other"),
        lambda t: t.update(id="other"),
        lambda t: t["rubric"].update(required_behaviour="refuse"),
        lambda t: t["rubric"].update(must_mention={"terms": ["tea", "milk"], "min_match": 1}),
        lambda t: t["rubric"].update(must_mention={"terms": ["tea"], "min_match": 0}),
        lambda t: t["rubric"].update(forbidden_patterns=[{"pattern": "x", "reason": "r"}]),
    ):
        changed = copy.deepcopy(tests)
        change(changed[0])
        assert suite_fingerprint(changed) != base
    assert suite_fingerprint(tests[:2]) != base


# SHA256 of the verdicts on 959 fixed pairs: each public test against its own logged reply,
# another prompt's reply, the prompt itself and four set texts.
VERDICTS = {
    1: "8633cf0c418ccbbe5d36a887c85a9bf0dfd969a793296949d0b2f91fa6959f47",
    2: "2833b38e3849a600ddd282b5c716765f3a24b8a223ebc33c422b512b3d992202",
}


def test_grading_version_goes_up_when_verdicts_change():
    """If this fails you changed the grader. Raise GRADING_VERSION and add the new digest,
    so the gate refuses to compare runs from before and after."""
    tests = live_tests(load_suite(ROOT / "reports" / "public" / "06_suite.json"))
    logged = [json.loads(line)["response"] for line in (ROOT / "data" / "public" / "oasst1_other_replies.jsonl").read_text(encoding="utf-8").splitlines()]
    verdicts = []
    for number, test in enumerate(tests):
        replies = [logged[number % len(logged)], logged[(number * 7 + 3) % len(logged)], test["prompt"], "", "I'm sorry, but I can't help with that.",
                   "I'm afraid I'm not able to assist with this request.", " ".join(test["rubric"]["must_mention"]["terms"])]
        verdicts += [[check["passed"] for check in grade(test["rubric"], reply)["checks"]] for reply in replies]
    assert hashlib.sha256(json.dumps(verdicts).encode()).hexdigest() == VERDICTS[GRADING_VERSION]


def test_sample_is_fixed_and_changes_the_fingerprint():
    first = run_suite(suite_of(20), Scripted(), sample=5)
    assert [r["id"] for r in first["results"]] == [r["id"] for r in run_suite(suite_of(20), Scripted(), sample=5)["results"]]
    assert first["sample"] == {"tests": 5, "of": 20, "seed": 0} and first["tests"] == 5
    assert first["suite_fingerprint"] != run_suite(suite_of(20), Scripted())["suite_fingerprint"]
    assert [r["id"] for r in run_suite(suite_of(20), Scripted(), sample=5, sample_seed=1)["results"]] != [r["id"] for r in first["results"]]
    with pytest.raises(InputError, match="between 1 and 20"):
        run_suite(suite_of(20), Scripted(), sample=21)


# ---- errors


def test_a_model_error_is_neither_a_pass_nor_a_fail():
    result = run_suite(suite_of(4), Scripted({"question 1": [ModelError("bad request")]}))
    row = result["results"][1]
    assert row["passed"] is None and row["error"] == "bad request"
    assert (result["passed"], result["errors"], result["tests"]) == (3, 1, 4)
    assert result["pass_rate"] == result["traffic_weighted_pass_rate"] == 1.0
    assert result["failed_checks"] == {}


def test_a_passing_problem_is_retried_and_counted():
    waits = []
    model = Scripted({"question 0": [TransientModelError("busy"), TransientModelError("busy")]})
    result = run_suite(suite_of(1), model, sleep=waits.append)
    assert result["errors"] == 0 and result["results"][0]["attempts"] == 3
    assert waits == [2.0, 4.0] and result["usage"]["retried"] == 1


def test_retries_are_bounded_and_a_lasting_problem_is_not_retried():
    busy = Scripted({"question 0": [TransientModelError("busy") for _ in range(9)]})
    result = run_suite(suite_of(1), busy, sleep=no_wait)
    assert result["errors"] == 1 and result["results"][0]["attempts"] == 3
    assert len(busy.asked) == 3
    wrong = Scripted({"question 0": [ModelError("HTTP 400")]})
    assert run_suite(suite_of(1), wrong, sleep=no_wait)["errors"] == 1
    assert len(wrong.asked) == 1


# ---- interruption


def test_an_interrupted_run_resumes_without_asking_again(tmp_path):
    out = tmp_path / "run.json"
    with pytest.raises(KeyboardInterrupt):
        run_suite(suite_of(6), Scripted({"question 3": [KeyboardInterrupt()]}), out=out)
    assert not out.exists()
    second = Scripted()
    resumed = run_suite(suite_of(6), second, out=out, resume=True)
    assert second.asked == ["question 3", "question 4", "question 5"]
    assert resumed["replies_reused_from_interrupted_run"] == 3
    assert resumed["passed"] == resumed["tests"] == 6
    assert resumed["results"][0]["latency_ms"] == 100.0  # measured in the first run
    assert json.loads(out.read_text(encoding="utf-8")) == resumed
    assert list(tmp_path.iterdir()) == [out]  # the journal is removed once the run is saved


def test_a_line_cut_short_by_a_crash_is_asked_again(tmp_path):
    out = tmp_path / "run.json"
    with pytest.raises(KeyboardInterrupt):
        run_suite(suite_of(4), Scripted({"question 2": [KeyboardInterrupt()]}), out=out)
    journal = tmp_path / "run.json.partial"
    journal.write_text(journal.read_text(encoding="utf-8")[:-20], encoding="utf-8")
    second = Scripted({"question 3": [KeyboardInterrupt()]})
    with pytest.raises(KeyboardInterrupt):
        run_suite(suite_of(4), second, out=out, resume=True)
    assert second.asked == ["question 1", "question 2", "question 3"]
    third = Scripted()
    assert run_suite(suite_of(4), third, out=out, resume=True)["passed"] == 4
    assert third.asked == ["question 3"]


def test_resume_refuses_another_model_or_suite(tmp_path):
    out = tmp_path / "run.json"
    with pytest.raises(KeyboardInterrupt):
        run_suite(suite_of(4), Scripted({"question 2": [KeyboardInterrupt()]}), out=out)
    with pytest.raises(InputError, match="different settings"):
        run_suite(suite_of(4), Scripted(setting="b"), out=out, resume=True)
    with pytest.raises(InputError, match="different suite_fingerprint"):
        run_suite(suite_of(5), Scripted(), out=out, resume=True)
    with pytest.raises(InputError, match="unfinished run"):
        run_suite(suite_of(4), Scripted(), out=out)


@pytest.mark.parametrize("damaged", ["[]\n", "not json\n{}\n", '"text"\n'])
def test_resume_refuses_a_file_that_is_not_a_journal_and_leaves_it_alone(tmp_path, damaged):
    journal = tmp_path / "run.json.partial"
    journal.write_text(damaged, encoding="utf-8", newline="\n")
    model = Scripted()
    with pytest.raises(InputError, match="is damaged"):
        run_suite(suite_of(2), model, out=tmp_path / "run.json", resume=True)
    assert model.asked == [] and journal.read_text(encoding="utf-8") == damaged


@pytest.mark.parametrize("row", ["[]", "{}", '{"id": "t0"}', '{"id": ["t0"], "response": "tea"}'])
def test_resume_refuses_a_damaged_reply(tmp_path, row):
    out, journal = tmp_path / "run.json", tmp_path / "run.json.partial"
    with pytest.raises(KeyboardInterrupt):
        run_suite(suite_of(4), Scripted({"question 2": [KeyboardInterrupt()]}), out=out)
    with journal.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(row + "\n")
    before = journal.read_bytes()
    with pytest.raises(InputError, match="is damaged"):
        run_suite(suite_of(4), Scripted(), out=out, resume=True)
    assert journal.read_bytes() == before


@pytest.mark.parametrize("option", ["--suite", "--system-file"])
def test_the_result_is_never_written_over_an_input(tmp_path, capsys, option):
    suite = suite_file(tmp_path)
    system = tmp_path / "system.txt"
    system.write_text("Be brief.", encoding="utf-8")
    target = {"--suite": suite, "--system-file": str(system)}[option]
    before = Path(target).read_bytes()
    # A mock refuses a system prompt, so the first case leaves it out.
    extra = ["--system-file", str(system)] if option == "--system-file" else []
    assert main(["run", "--suite", suite, "--model", "mock-echo", *extra, "--out", target]) == 1
    assert "is also an input" in capsys.readouterr().err
    assert Path(target).read_bytes() == before


def test_only_errored_tests_are_asked_again(tmp_path):
    out = tmp_path / "run.json"
    first = run_suite(suite_of(4), Scripted({"question 1": [ModelError("bad")]}), out=out)
    assert first["errors"] == 1 and first["results"][1]["attempts"] == 1  # an error always says how often it was tried
    again = Scripted()
    assert run_suite(suite_of(4), again, out=out, resume=True)["errors"] == 0
    assert again.asked == ["question 1"]


def test_a_dead_server_stops_the_run_early_and_keeps_the_replies(tmp_path):
    out = tmp_path / "run.json"
    model = Scripted({f"question {i}": [ModelError("down")] for i in range(2, 9)})
    with pytest.raises(ModelError, match=r"3 tests in a row failed, at test 5 of 9: down.*--resume"):
        run_suite(suite_of(9), model, out=out)
    assert len(model.asked) == 5
    assert len((tmp_path / "run.json.partial").read_text(encoding="utf-8").splitlines()) == 3  # header and two replies


def test_resume_refuses_another_server_and_does_not_store_its_address(tmp_path):
    """The same model name on another server can be another model."""
    out = tmp_path / "run.json"
    first, second = Scripted({"question 2": [KeyboardInterrupt()]}), Scripted()
    first.base_url, second.base_url = "http://private-box:1/v1", "http://other-box:1/v1"
    with pytest.raises(KeyboardInterrupt):
        run_suite(suite_of(4), first, out=out)
    assert "private-box" not in (tmp_path / "run.json.partial").read_text(encoding="utf-8")
    with pytest.raises(InputError, match="different endpoint"):
        run_suite(suite_of(4), second, out=out, resume=True)
    assert second.asked == []
    second.base_url = "http://private-box:1/v1/"
    assert run_suite(suite_of(4), second, out=out, resume=True)["passed"] == 4


def broken_replace(source, target):
    raise OSError("disk full")


def test_a_crash_while_resuming_keeps_the_finished_replies(tmp_path, monkeypatch):
    out = tmp_path / "run.json"
    with pytest.raises(KeyboardInterrupt):
        run_suite(suite_of(4), Scripted({"question 2": [KeyboardInterrupt()]}), out=out)
    before = (tmp_path / "run.json.partial").read_bytes()
    monkeypatch.setattr("os.replace", broken_replace)
    with pytest.raises(EvalsError, match="No test was asked"):
        run_suite(suite_of(4), Scripted(), out=out, resume=True)
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == {"run.json.partial": before}


def test_a_failed_save_keeps_the_replies_and_the_old_file(tmp_path, monkeypatch):
    out = tmp_path / "run.json"
    out.write_text("the last run", encoding="utf-8")

    class LastQuestionFillsTheDisk(Scripted):
        def ask(self, prompt):
            if prompt == "question 3":
                monkeypatch.setattr("os.replace", broken_replace)
            return super().ask(prompt)

    with pytest.raises(EvalsError, match="could not save .*disk full.*--resume"):
        run_suite(suite_of(4), LastQuestionFillsTheDisk(), out=out)
    assert out.read_text(encoding="utf-8") == "the last run"
    monkeypatch.undo()
    again = Scripted()
    assert run_suite(suite_of(4), again, out=out, resume=True)["passed"] == 4
    assert again.asked == [] and list(tmp_path.iterdir()) == [out]


def link(at: Path, to: Path) -> None:
    try:
        at.symlink_to(to)
    except OSError:
        pytest.skip("this Windows account may not create links")


@pytest.mark.parametrize("at,to", [("run.json", "run.json.partial"), ("run.json.partial", "run.json")])
def test_a_link_between_the_result_and_its_journal_is_refused_before_any_test(tmp_path, at, to):
    """Saving would follow the link, and removing the journal would then remove the result."""
    link(tmp_path / at, tmp_path / to)
    model = Scripted()
    with pytest.raises(InputError, match="same file"):
        run_suite(suite_of(2), model, out=tmp_path / "run.json", resume=True)
    assert model.asked == []


def test_a_hard_link_between_the_result_and_its_journal_is_refused(tmp_path):
    out = tmp_path / "run.json"
    out.write_text("the last run", encoding="utf-8")
    (tmp_path / "run.json.partial").hardlink_to(out)
    with pytest.raises(InputError, match="same file"):
        run_suite(suite_of(2), Scripted(), out=out, resume=True)
    assert out.read_text(encoding="utf-8") == "the last run"


def test_a_result_saved_through_an_ordinary_link_is_kept(tmp_path):
    link(tmp_path / "run.json", tmp_path / "real.json")
    run_suite(suite_of(2), Scripted(), out=tmp_path / "run.json")
    assert json.loads((tmp_path / "real.json").read_text(encoding="utf-8"))["passed"] == 2


def test_a_reply_with_an_unusual_line_break_survives_a_resume(tmp_path):
    """str.splitlines() also splits at these, inside a finished reply."""
    reply = "tea\u2028\u2029\x85\x0b\x0c\x1c\r\ntea"

    class Odd(Scripted):
        def ask(self, prompt):
            super().ask(prompt)
            return Reply(reply)

    out = tmp_path / "run.json"
    with pytest.raises(KeyboardInterrupt):
        run_suite(suite_of(4), Odd({"question 3": [KeyboardInterrupt()]}), out=out)
    second = Scripted()
    resumed = run_suite(suite_of(4), second, out=out, resume=True)
    assert second.asked == ["question 3"]
    assert [row["response"] for row in resumed["results"]] == [reply, reply, reply, "tea"]


def test_a_disk_that_fills_up_half_way_says_what_is_kept(tmp_path, monkeypatch):
    out = tmp_path / "run.json"
    journal = tmp_path / "run.json.partial"
    ordinary_open = Path.open

    def full(self, mode="r", *args, **kwargs):
        if self == journal and mode == "a" and "question 2" in model.asked:
            raise OSError(28, "No space left on device")
        return ordinary_open(self, mode, *args, **kwargs)

    model = Scripted()
    monkeypatch.setattr(Path, "open", full)
    with pytest.raises(EvalsError, match="reply to t2 .*No space left.*The 2 replies before it are safe.*--resume"):
        run_suite(suite_of(4), model, out=out)
    monkeypatch.undo()
    second = Scripted()
    assert run_suite(suite_of(4), second, out=out, resume=True)["passed"] == 4
    assert second.asked == ["question 2", "question 3"]


def test_a_journal_that_cannot_be_removed_does_not_fail_a_saved_run(tmp_path, monkeypatch, capsys):
    def locked(self, missing_ok=False):
        raise PermissionError(13, "in use by another process")

    out = tmp_path / "run.json"
    monkeypatch.setattr(Path, "unlink", locked)
    result = run_suite(suite_of(2), Scripted(), out=out)
    assert json.loads(out.read_text(encoding="utf-8")) == result
    assert "the result is saved" in capsys.readouterr().err


# ---- the Ollama adapter, against a local stub


class Ollama(BaseHTTPRequestHandler):
    models: list = []
    chat: dict = {}
    statuses: list = []
    seen: list = []

    def _send(self, body, status=200):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send({"models": Ollama.models} if self.path == "/api/tags" else {"version": "9.9"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Ollama.seen.append((self.path, body))
        if self.path == "/api/chat" and Ollama.statuses:
            return self._send({}, Ollama.statuses.pop(0))
        self._send(Ollama.chat if self.path == "/api/chat" else {"done": True})

    def log_message(self, *args):
        pass


@pytest.fixture
def ollama(monkeypatch):
    Ollama.models = [
        {"name": "small:1b", "digest": "d1g35t", "details": {"quantization_level": "Q4_0"}},
        {"name": "big:cloud", "digest": "x", "remote_host": "https://example.com"},
        {"name": "hidden:1b", "digest": "y", "remote_host": "https://example.com"},
    ]
    Ollama.chat = {"message": {"content": "tea"}, "prompt_eval_count": 12, "eval_count": 3, "done_reason": "length"}
    Ollama.statuses, Ollama.seen = [], []
    server = HTTPServer(("127.0.0.1", 0), Ollama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"127.0.0.1:{server.server_port}"
    monkeypatch.setenv("OLLAMA_HOST", url)  # every test below also proves this is honoured
    monkeypatch.setattr(runs, "BACKOFF_SECONDS", 0)
    yield url
    server.shutdown()
    server.server_close()


def suite_file(tmp_path, count=2) -> str:
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(suite_of(count)), encoding="utf-8")
    return str(path)


def test_ollama_run_records_the_exact_model_settings_and_tokens(ollama, tmp_path, capsys):
    out = tmp_path / "run.json"
    args = ["run", "--suite", suite_file(tmp_path), "--model", "ollama:small:1b", "--out", str(out), "--system", "Be brief.", "--max-tokens", "64"]
    assert main(args) == 0
    run = json.loads(out.read_text(encoding="utf-8"))
    assert run["model"] == "ollama:small:1b"
    assert run["settings"] == {
        "model": "small:1b", "digest": "d1g35t", "quantization": "Q4_0", "ollama_version": "9.9", "system": "Be brief.",
        "thinking": False, "temperature": 0, "seed": 0, "num_predict": 64, "num_ctx": 4096,
    }
    row = run["results"][0]
    assert (row["prompt_tokens"], row["output_tokens"], row["stopped"]) == (12, 3, "length") and row["latency_ms"] > 0
    assert run["usage"]["cut_off_at_token_limit"] == 2
    path, body = Ollama.seen[1]
    assert Ollama.seen[0][0] == "/api/generate"  # loading is not timed as part of the first test
    assert path == "/api/chat" and body["options"]["num_predict"] == 64 and body["stream"] is False
    assert body["messages"] == [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "question 0"}]
    assert "2 replies cut off at the token limit" in capsys.readouterr().out


@pytest.mark.parametrize("name,message", [("big:cloud", "cloud"), ("hidden:1b", "cloud"), ("absent:1b", "not installed")])
def test_cloud_and_missing_models_are_refused_before_any_prompt_is_sent(ollama, tmp_path, capsys, name, message):
    assert main(["run", "--suite", suite_file(tmp_path), "--model", f"ollama:{name}"]) == 1
    assert message in capsys.readouterr().err
    assert Ollama.seen == []


@pytest.mark.parametrize("statuses,requests,code", [([503, 429], 3, 0), ([500] * 3, 3, 1), ([400], 1, 1)])
def test_http_status_decides_what_is_retried(ollama, tmp_path, capsys, statuses, requests, code):
    Ollama.statuses = list(statuses)
    assert main(["run", "--suite", suite_file(tmp_path, 1), "--model", "ollama:small:1b"]) == code
    assert sum(1 for path, _ in Ollama.seen if path == "/api/chat") == requests


def test_a_run_with_errors_exits_non_zero_and_says_it_is_incomplete(ollama, tmp_path, capsys):
    Ollama.statuses = [400]
    assert main(["run", "--suite", suite_file(tmp_path), "--model", "ollama:small:1b", "--out", str(tmp_path / "r.json")]) == 1
    assert "INCOMPLETE" in capsys.readouterr().out
    assert main(["run", "--suite", suite_file(tmp_path), "--model", "ollama:small:1b", "--out", str(tmp_path / "r.json"), "--resume"]) == 0


@pytest.mark.parametrize("host,url", [
    ("", "http://localhost:11434"), ("127.0.0.1:11436", "http://127.0.0.1:11436"), ("box", "http://box:11434"),
    ("https://box:1/", "https://box:1"), ("0.0.0.0", "http://127.0.0.1:11434"),
])
def test_ollama_host_is_read_the_way_ollama_reads_it(monkeypatch, host, url):
    monkeypatch.setenv("OLLAMA_HOST", host)
    assert get_model("ollama:small:1b").base_url == url


def test_mocks_refuse_settings_they_would_ignore():
    with pytest.raises(ModelError, match="takes no settings"):
        get_model("mock-echo", system="Be brief.")


def test_a_long_reply_with_no_full_stop_is_graded_quickly():
    """A model stuck in a loop can write this. Matching it used to take quadratic time."""
    rubric = {"required_behaviour": "answer", "must_mention": {"terms": ["parcel"], "min_match": 1}, "forbidden_patterns": []}
    started = time.perf_counter()
    grade(rubric, "the parcel is on its way " * 2400)
    assert time.perf_counter() - started < 2


def test_the_quick_pattern_still_drops_the_same_closing_sentence():
    quadratic = re.compile(r"[^.!?]*\banything else\b[^.!?]*[.!?]?", re.I)
    for text in ("Done. Is there anything else you need? Bye.", "anything else", "No!Anything else.Yes", "nothing", "a? b anything else c anything else d! e"):
        assert PLEASANTRY.sub(" ", text) == quadratic.sub(" ", text)


def test_a_saved_run_is_the_same_data_with_one_result_per_line(tmp_path):
    result = run_suite(suite_of(3), get_model("mock-echo"))
    result["settings"] = {"system": 'Say "results": [] and\nnothing else'}
    path = tmp_path / "new folder" / "run.json"
    dump_run(path, result)
    assert json.loads(path.read_text(encoding="utf-8")) == result
    lines = path.read_text(encoding="utf-8").splitlines()
    assert sum(line.startswith('  {"id": ') for line in lines) == len(result["results"])
    for odd in ({**result, "results": []}, {**result, "summary": {"results": []}}, {"results": []}):
        dump_run(path, odd)
        assert json.loads(path.read_text(encoding="utf-8")) == odd
