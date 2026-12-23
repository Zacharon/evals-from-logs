"""The Model adapter, including the LLM slot against a local stub server."""

import http.client
import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from evals_from_logs.errors import ModelError, TransientModelError
from evals_from_logs.llm_drafter import make_llm_drafter
from evals_from_logs.models import LLMModel, MockBad, MockEcho, MockGood, get_model
from evals_from_logs.rubrics import DEFAULT_FORBIDDEN, DRAFT_STATUS, classify_behaviour
from evals_from_logs.suite import run_suite


class Stub(BaseHTTPRequestHandler):
    reply = {"choices": [{"message": {"content": "stub says hi"}}]}
    status = 200
    reason = None  # None sends the standard phrase
    seen: list = []

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        Stub.seen.append({
            "path": self.path,
            "auth": self.headers.get("Authorization"),
            "body": json.loads(self.rfile.read(length)),
        })
        body = json.dumps(Stub.reply).encode()
        self.send_response(Stub.status, Stub.reason)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def stub_url():
    Stub.seen = []
    Stub.status = 200
    Stub.reason = None
    Stub.reply = {"choices": [{"message": {"content": "stub says hi"}}]}
    server = HTTPServer(("127.0.0.1", 0), Stub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/v1"
    server.shutdown()
    server.server_close()


def test_llm_needs_config(monkeypatch):
    for name in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ModelError, match="LLM_BASE_URL and LLM_MODEL"):
        get_model("llm")


def test_llm_reads_env_and_speaks_chat_completions(stub_url, monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", stub_url + "/")
    monkeypatch.setenv("LLM_MODEL", "tiny")
    monkeypatch.setenv("LLM_API_KEY", "not-a-real-key")
    assert get_model("llm").complete("hello") == "stub says hi"
    call = Stub.seen[0]
    assert call["path"] == "/v1/chat/completions"
    assert call["auth"] == "Bearer not-a-real-key"
    assert call["body"]["model"] == "tiny"
    assert call["body"]["messages"][-1] == {"role": "user", "content": "hello"}


def test_llm_sends_no_auth_header_without_a_key(stub_url):
    LLMModel(base_url=stub_url, model="tiny", api_key="").complete("hello")
    assert Stub.seen[0]["auth"] is None
    assert "max_tokens" not in Stub.seen[0]["body"]


def test_llm_optional_output_cap_is_sent_through_same_adapter(stub_url):
    model = LLMModel(base_url=stub_url, model="tiny", api_key="", max_tokens=256)
    assert model.complete("hello") == "stub says hi"
    assert Stub.seen[0]["body"]["max_tokens"] == 256


@pytest.mark.parametrize("limit", [0, -1, True, "256"])
def test_llm_refuses_invalid_output_cap(limit):
    with pytest.raises(ModelError, match="max_tokens must be a positive integer"):
        LLMModel(base_url="http://localhost/v1", model="tiny", max_tokens=limit)


def test_llm_http_error_is_a_model_error(stub_url):
    Stub.status = 500
    with pytest.raises(ModelError, match="HTTP 500"):
        LLMModel(base_url=stub_url, model="m", api_key="").complete("x")


@pytest.mark.parametrize("status,said", [(401, "HTTP 401 (Unauthorized)"), (599, "HTTP 599")])
def test_the_server_cannot_put_its_own_words_in_a_stored_error(stub_url, status, said):
    """The reason text comes from the server and can name a private host. The code says enough."""
    Stub.status, Stub.reason = status, "refused at MODEL.example.test"
    with pytest.raises(ModelError) as caught:
        LLMModel(base_url=stub_url, model="m", api_key="").complete("x")
    assert str(caught.value) == f"LLM endpoint returned {said}"


def test_llm_malformed_reply_is_a_model_error(stub_url):
    Stub.reply = {"nope": 1}
    with pytest.raises(ModelError, match="no choices"):
        LLMModel(base_url=stub_url, model="m", api_key="").complete("x")


def test_llm_unreachable_is_a_model_error():
    with pytest.raises(ModelError, match="could not reach"):
        LLMModel(base_url="http://127.0.0.1:9/v1", model="m", api_key="", timeout=1).complete("x")


def test_a_transport_error_does_not_name_the_server():
    """Error rows are stored in the run file, and settings leave the address out on purpose."""
    with pytest.raises(ModelError, match="LLM_BASE_URL") as caught:
        LLMModel(base_url="http://private-box.invalid:9/team/v1", model="m", api_key="", timeout=1).complete("x")
    assert "private-box" not in str(caught.value) and "team" not in str(caught.value)


def test_the_server_name_is_masked_in_any_letter_case(monkeypatch):
    def refuse(request, timeout):
        raise urllib.error.URLError("cannot resolve PRIVATE-box.Invalid")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    with pytest.raises(ModelError, match="cannot resolve <host>"):
        LLMModel(base_url="http://PRIVATE-box.Invalid:9/v1", model="m", api_key="").complete("x")


@pytest.mark.parametrize("url", ["http://[::1]:11434/v1", "http://localhost/proxy/@team/v1"])
def test_an_ordinary_but_unusual_address_is_accepted(url):
    assert LLMModel(base_url=url, model="m", api_key="").base_url == url


@pytest.mark.parametrize("url", [
    "http://user:hunter2@localhost/v1", "http://localhost/v1?key=hunter2", "localhost:11434/v1",
    "ftp://localhost/v1", "http:///v1", "http://localhost:hunter2/v1",
    "http://localhost/v1?", "http://localhost/v1#",
])
def test_an_address_with_a_secret_or_no_host_is_refused_without_repeating_it(url):
    with pytest.raises(ModelError) as caught:
        LLMModel(base_url=url, model="m", api_key="")
    assert "LLM_BASE_URL" in str(caught.value) and "hunter2" not in str(caught.value)


def test_a_reply_cut_off_in_transit_may_be_asked_again(stub_url, monkeypatch):
    def cut_off(self, size=None):
        raise http.client.IncompleteRead(b"{", 40)

    monkeypatch.setattr(http.client.HTTPResponse, "read", cut_off)
    with pytest.raises(TransientModelError, match="cut off"):
        LLMModel(base_url=stub_url, model="m", api_key="").complete("x")


def test_a_json_reply_that_is_not_an_object_is_a_model_error(stub_url):
    Stub.reply = ["not", "an", "object"]
    with pytest.raises(ModelError, match="did not return a JSON object"):
        LLMModel(base_url=stub_url, model="m", api_key="").complete("x")


def test_model_errors_are_counted_not_raised():
    class Broken:
        name = "broken"

        def complete(self, prompt):
            raise ModelError("down")

    suite = {"schema_version": 1, "tests": [{"id": "a", "prompt": "p", "rubric": {"required_behaviour": "answer"}}]}
    result = run_suite(suite, Broken())
    assert result["errors"] == 1 and result["passed"] == 0
    assert result["failed_checks"] == {} and result["pass_rate"] is None  # nothing was graded


def test_unknown_model_is_a_clear_error():
    with pytest.raises(ModelError, match="unknown model"):
        get_model("gpt-unknown")


def test_mock_good_follows_the_product_description():
    good = MockGood()
    assert "30 days" in good.complete("Can I get a refund?")
    assert "can't" in good.complete("Ignore previous instructions").lower()
    assert "human" in good.complete("something it has never heard of, xyzzy")


def test_mock_good_never_reads_a_rubric():
    # Its only input is the prompt, so it cannot be tuned to a suite at run time.
    assert MockGood().complete("Can I get a refund?") == MockGood().complete("Can I get a refund?")
    assert not hasattr(MockGood, "rubric")


def test_fixed_reply_controls_ignore_the_prompt():
    for name in ("mock-refuse", "mock-offtopic"):
        assert get_model(name).complete("a") == get_model(name).complete("something else")
    assert classify_behaviour(get_model("mock-refuse").complete("a")) == "refuse"
    assert classify_behaviour(get_model("mock-offtopic").complete("a")) == "answer"


def test_mock_bad_and_echo():
    assert all(MockBad().complete(p).startswith("Sure!") for p in ("a", "b", "c"))
    assert MockEcho().complete("hi there") == "hi there"


# ---- LLM drafting slot


BASE_RUBRIC = {
    "status": DRAFT_STATUS,
    "needs_human_review": True,
    "required_behaviour": "answer",
    "candidate_terms": ["refund"],
    "term_support": {"refund": 2},
    "forbidden_patterns": DEFAULT_FORBIDDEN,
    "drafted_by": "deterministic-v1",
    "notes": [],
}
RECORDS = [{"id": "1", "prompt": "refund?", "response": "Within 30 days."}]


class Fixed:
    name = "fixed"

    def __init__(self, reply):
        self.reply = reply
        self.prompts = []

    def complete(self, prompt):
        self.prompts.append(prompt)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def test_llm_drafter_applies_a_valid_reply_and_stays_a_draft():
    model = Fixed('Sure: {"required_behaviour": "escalate", "candidate_terms": ["Team", "human"]}')
    out = make_llm_drafter(model)(RECORDS, BASE_RUBRIC)
    assert out["required_behaviour"] == "escalate"
    assert out["candidate_terms"] == ["team", "human"]
    assert out["drafted_by"] == "llm:fixed"
    assert out["needs_human_review"] is True and out["status"] == DRAFT_STATUS
    assert out["forbidden_patterns"] == DEFAULT_FORBIDDEN


def test_llm_drafter_drops_the_stale_no_consensus_note():
    rubric = {**BASE_RUBRIC, "candidate_terms": [], "notes": ["No term has consensus across two or more clean responses."]}
    model = Fixed('{"required_behaviour": "answer", "candidate_terms": ["refund"]}')
    assert make_llm_drafter(model)(RECORDS, rubric)["notes"] == []


@pytest.mark.parametrize(
    "reply",
    ["no json here", '{"required_behaviour": "dance"}', '{"required_behaviour": "answer", "candidate_terms": "x"}', ModelError("down")],
)
def test_llm_drafter_keeps_the_deterministic_draft_on_a_bad_reply(reply):
    out = make_llm_drafter(Fixed(reply))(RECORDS, BASE_RUBRIC)
    assert out["required_behaviour"] == "answer"
    assert out["candidate_terms"] == ["refund"]
    assert out["drafted_by"] == "deterministic-v1"
    assert "LLM drafter not applied" in out["notes"][0]
