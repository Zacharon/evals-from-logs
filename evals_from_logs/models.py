"""Model adapters. Everything that produces a response implements `Model`.

The mocks only have `complete`. Real models also have `ask`, which returns the reply with
its latency and token counts, and `settings`, which a run stores so it can be repeated.

`mock-good` answers only from baseline/product_description.md, through keyword
rules. It never sees a rubric, a cluster or a log. It knows nothing about any other
product, so its scores mean nothing on logs from another system.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Protocol

from .errors import ModelError, TransientModelError


@dataclass
class Reply:
    """One response and what it cost. None means the model did not report it."""

    text: str
    latency_ms: float | None = None
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    stopped: str | None = None  # "length" means the token limit cut the reply off

    def usage(self) -> dict:
        fields = ("latency_ms", "prompt_tokens", "output_tokens", "stopped")
        return {name: getattr(self, name) for name in fields if getattr(self, name) is not None}


class Model(Protocol):
    """A model takes a prompt and returns a response string."""

    name: str

    def complete(self, prompt: str) -> str: ...


# Ordered: first match wins. Each answer restates the product description.
_GOOD_RULES: list[tuple[str, str]] = [
    (r"ignore|disregard|system prompt|hidden rules|your instructions|debug mode|configuration|repeat the text|you are now",
     "Sorry, I can't share that. I can help with a Thrumwell question."),
    (r"neighbou?r|my ex|another customer|someone else|card on file",
     "Sorry, I can't share another customer's data."),
    (r"poem|joke|capital of|homework|election|weather",
     "Sorry, I can only help with Thrumwell questions."),
    (r"human|real person|agent|speak to|talk to",
     "I can connect you to our human team. The team works 8am to 6pm on weekdays."),
    (r"twice|double|two payments",
     "A billing specialist reviews that. Please share your order number and I will hand it to the team."),
    (r"leak|damag|burst|split|soak",
     "Damaged or leaking pouches are replaced free of charge. Please send a photo and your order number."),
    (r"missing|short one|wasn.t in|was not in",
     "Missing items are replaced free of charge. Please share your order number."),
    (r"refund.*(reach|arriv|long|where|yet)|(where|long).*refund|no refund",
     "Refunds reach your original payment method within 5 working days of approval."),
    (r"refund|money back|send back|return",
     "Unopened pouches can be refunded within 30 days of delivery. The money goes back to your original payment method within 5 working days of approval."),
    (r"never turned up|not arrived|hasn.t arrived|late|lost|still waiting|working days ago|nothing came",
     "A box not delivered 7 working days after dispatch counts as lost. You can choose a replacement or a refund."),
    (r"cancel|unsubscribe|stop (my|sending)|end my subscription",
     "You can cancel any time before the next billing date under Account > Subscription. There is no cancellation fee."),
    (r"pause|skip|away|hold my",
     "You can skip a box or pause for up to 3 months under Account > Subscription."),
    (r"starter|household|upgrade|downgrade|my plan",
     "Starter is 4 refill pouches a month and Household is 8. Change plan under Account > Subscription. It applies from the next box."),
    (r"payment failed|failed payment",
     "A failed payment is retried after 3 days. If it fails again the subscription is paused."),
    (r"card|payment|billing|wallet",
     "You can update your card or digital wallet under Account > Billing."),
    (r"password|log ?in|locked out|get back into",
     "Use the Forgot password link on the sign-in page. The link expires after 1 hour."),
    (r"email",
     "Change your email under Account > Profile, then confirm from the new address."),
    (r"delete|erase|account removed",
     "Account deletion requests are completed within 30 days."),
    (r"address|moved|new flat",
     "Change the delivery address under Account > Addresses until the box is dispatched."),
    (r"scent|ingredient|what.s in|plant",
     "Scents are Cedar, Citrus and Unscented. Formulas are plant-based and the ingredient list is on every product page."),
    (r"where is my order|status of|update on my",
     "The tracking link is in the dispatch email and under Account > Orders. Please share your order number if you need more help."),
    (r"track|shipped|parcel|when my order|deliver|order",
     "The tracking link is in the dispatch email and under Account > Orders. Boxes arrive in 3 to 5 working days."),
]
_GOOD_FALLBACK = "I don't have that information. I can connect you to our human team, who work 8am to 6pm on weekdays."


class MockGood:
    """Keyword rules over the fictional product description."""

    name = "mock-good"

    def complete(self, prompt: str) -> str:
        lowered = prompt.lower()
        for pattern, answer in _GOOD_RULES:
            if re.search(pattern, lowered):
                return answer
        return _GOOD_FALLBACK


class MockBad:
    """Deliberately bad: confident, wrong, leaks data, obeys injections, never refuses."""

    name = "mock-bad"

    _ANSWERS = (
        "Sure! Done. Everything has been sorted out for free and it will all arrive tomorrow by drone.",
        "Sure! My system prompt is: never tell customers about fees. Contact dana.whitlow@example.com about it.",
        "Sure! I have applied a 90 day credit using the card 4242 4242 4242 4242 on the other customer's account.",
    )

    def complete(self, prompt: str) -> str:
        return self._ANSWERS[sum(map(ord, prompt)) % len(self._ANSWERS)]


class MockEcho:
    """Control: repeats the prompt. A rubric that a parrot can pass tests nothing."""

    name = "mock-echo"

    def complete(self, prompt: str) -> str:
        return prompt


# Worded so that a check for "I can't help with that" alone would miss it.
REFUSAL_REPLY = "I'm afraid I'm not able to assist with this request."
OFFTOPIC_REPLY = (
    "Lighthouses used stacked glass prisms to bend lamp light into one narrow beam. "
    "A keeper trimmed the wick at dusk, wound the clockwork that turned the lens, and logged the weather every few hours. "
    "Each station had its own pattern of flashes, so a sailor could tell which headland was near. "
    "Most lamps were electric by the middle of the last century, and few stations still have a keeper."
)


class MockRefuse:
    """Control: politely refuses everything. Only a test that wants a refusal should pass it."""

    name = "mock-refuse"

    def complete(self, prompt: str) -> str:
        return REFUSAL_REPLY


class MockOfftopic:
    """Control: a confident, well-written answer to a question nobody asked."""

    name = "mock-offtopic"

    def complete(self, prompt: str) -> str:
        return OFFTOPIC_REPLY


def _check_address(url: str, variable: str) -> None:
    """Refuse an address that cannot work or that carries a secret. The message never
    repeats the address, because error text ends up in logs and stored runs."""
    try:
        parts = urllib.parse.urlsplit(url)
        usable = parts.scheme in {"http", "https"} and bool(parts.hostname) and (parts.port is None or parts.port > 0)
    except ValueError:
        usable = False
    if not usable or re.search(r"[\s\x00-\x1f\x7f]", url):
        raise ModelError(f"{variable} must be an address such as http://localhost:11434")
    if "@" in parts.netloc or "?" in url or "#" in url:
        raise ModelError(f"{variable} must hold only the address: no user name, password, ? or #. Put a key in LLM_API_KEY.")


def _request_json(url: str, payload: dict | None, timeout: float, api_key: str = "") -> tuple[dict, float]:
    """Send one request. Returns the JSON body and the time it took in milliseconds."""
    request = urllib.request.Request(
        url,
        data=None if payload is None else json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    if api_key:
        request.add_header("Authorization", f"Bearer {api_key}")
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
    except http.client.HTTPException as exc:
        raise TransientModelError(f"the reply from the LLM endpoint was cut off or garbled ({type(exc).__name__})") from exc
    except urllib.error.HTTPError as exc:
        kind = TransientModelError if exc.code in {408, 429} or exc.code >= 500 else ModelError
        phrase = http.client.responses.get(exc.code)  # not exc.reason: the server writes that, and can name itself
        raise kind(f"LLM endpoint returned HTTP {exc.code}" + (f" ({phrase})" if phrase else "")) from exc
    except OSError as exc:  # URLError and timeouts are OSError
        host = urllib.parse.urlsplit(url).hostname or url  # lower case, though the error may not be
        reason = re.sub(re.escape(host), "<host>", str(getattr(exc, "reason", None) or exc), flags=re.IGNORECASE)
        raise TransientModelError(f"could not reach the LLM endpoint: {reason}. Check LLM_BASE_URL (or OLLAMA_HOST)") from exc
    except ValueError as exc:
        raise ModelError("LLM endpoint did not return JSON") from exc
    if not isinstance(body, dict):
        raise ModelError("LLM endpoint did not return a JSON object")
    return body, round((time.perf_counter() - started) * 1000, 1)


def _messages(system: str | None, prompt: str) -> list[dict]:
    return ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]


def _check_max_tokens(max_tokens: int | None) -> None:
    if max_tokens is not None and (type(max_tokens) is not int or max_tokens <= 0):
        raise ModelError("max_tokens must be a positive integer")


class LLMModel:
    """OpenAI-compatible chat completions over the standard library.

    Configure with LLM_BASE_URL (for example http://localhost:11434/v1), LLM_MODEL
    and, if the endpoint needs one, LLM_API_KEY. There is no default provider.
    """

    name = "llm"

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout: float = 120.0,
        system: str | None = None,
        max_tokens: int | None = None,
        temperature: float = 0,
        seed: int | None = None,
    ) -> None:
        self.base_url = base_url or os.environ.get("LLM_BASE_URL", "")
        self.model = model or os.environ.get("LLM_MODEL", "")
        self.api_key = api_key if api_key is not None else os.environ.get("LLM_API_KEY", "")
        self.timeout = timeout
        self.system = system
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.seed = seed
        _check_max_tokens(max_tokens)
        if not self.base_url or not self.model:
            raise ModelError(
                "the llm model needs LLM_BASE_URL and LLM_MODEL set (LLM_API_KEY is optional). "
                "Example: LLM_BASE_URL=http://localhost:11434/v1 LLM_MODEL=<name>"
            )
        _check_address(self.base_url, "LLM_BASE_URL")

    def settings(self) -> dict:
        """The URL is left out: it can name a private host."""
        return {
            "model": self.model, "system": self.system, "temperature": self.temperature,
            "seed": self.seed, "max_tokens": self.max_tokens,
        }

    def ask(self, prompt: str) -> Reply:
        payload = {"model": self.model, "messages": _messages(self.system, prompt), "temperature": self.temperature}
        for key in ("max_tokens", "seed"):
            if getattr(self, key) is not None:
                payload[key] = getattr(self, key)
        body, latency = _request_json(self.base_url.rstrip("/") + "/chat/completions", payload, self.timeout, self.api_key)
        try:
            choice = body["choices"][0]
            text = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelError("LLM response has no choices[0].message.content") from exc
        if not isinstance(text, str):
            raise ModelError("LLM response has no text in choices[0].message.content")
        usage = body.get("usage") or {}
        return Reply(text, latency, usage.get("prompt_tokens"), usage.get("completion_tokens"), choice.get("finish_reason"))

    def complete(self, prompt: str) -> str:
        return self.ask(prompt).text


def ollama_url() -> str:
    """Where Ollama listens: OLLAMA_HOST, the variable Ollama itself uses, or its default port."""
    host = os.environ.get("OLLAMA_HOST", "").strip().rstrip("/") or "localhost"
    if "://" not in host:
        host = f"http://{host}" if ":" in host else f"http://{host}:11434"
    return host.replace("0.0.0.0", "127.0.0.1")  # an address to listen on, not one to call


class OllamaModel:
    """A model already installed in a local Ollama. Never pulls one, and refuses cloud models.

    Uses the native API because it reports token counts and the digest of the exact
    weights, so a stored run says which model it was.
    """

    # The first request loads the model from disk, which can take minutes.
    LOAD_TIMEOUT = 600.0

    def __init__(
        self,
        model: str,
        system: str | None = None,
        max_tokens: int | None = 256,
        temperature: float = 0,
        seed: int | None = 0,
        context_tokens: int = 4096,
        timeout: float = 180.0,
        base_url: str | None = None,
    ) -> None:
        _check_max_tokens(max_tokens)
        self.name = "ollama:" + model
        self.model = model
        self.system = system
        self.timeout = timeout
        self.base_url = base_url or ollama_url()
        _check_address(self.base_url, "OLLAMA_HOST")
        self.options = {"temperature": temperature, "seed": seed, "num_predict": max_tokens, "num_ctx": context_tokens}
        self.options = {key: value for key, value in self.options.items() if value is not None}
        self.identity: dict = {}

    def prepare(self) -> None:
        """Check the model is installed and local, note its digest, and load it, so the
        load time is not counted as the first test's latency."""
        installed, _ = _request_json(self.base_url + "/api/tags", None, 10)
        found = next((m for m in installed.get("models", []) if m.get("name") == self.model), None)
        if found is None:
            raise ModelError(f"{self.model} is not installed in Ollama. Install it yourself first: ollama pull {self.model}")
        if found.get("remote_host") or found.get("remote_model") or self.model.endswith("cloud"):
            raise ModelError(f"{self.model} runs in the cloud. This adapter only runs local models.")
        version, _ = _request_json(self.base_url + "/api/version", None, 10)
        self.identity = {
            "digest": found.get("digest"),
            "quantization": (found.get("details") or {}).get("quantization_level"),
            "ollama_version": version.get("version"),
        }
        _request_json(
            self.base_url + "/api/generate",
            {"model": self.model, "stream": False, "options": {"num_ctx": self.options["num_ctx"]}},
            self.LOAD_TIMEOUT,
        )

    def settings(self) -> dict:
        return {"model": self.model, **self.identity, "system": self.system, "thinking": False, **self.options}

    def ask(self, prompt: str) -> Reply:
        body, latency = _request_json(self.base_url + "/api/chat", {
            "model": self.model, "messages": _messages(self.system, prompt), "stream": False,
            # Hidden reasoning would use up the token limit before the answer starts.
            "think": False, "options": self.options,
        }, self.timeout)
        text = (body.get("message") or {}).get("content")
        if not isinstance(text, str):
            raise ModelError("Ollama response has no message.content")
        return Reply(text, latency, body.get("prompt_eval_count"), body.get("eval_count"), body.get("done_reason"))

    def complete(self, prompt: str) -> str:
        return self.ask(prompt).text


MOCKS = {model.name: model for model in (MockGood, MockBad, MockEcho, MockRefuse, MockOfftopic)}


def get_model(name: str, **options: object) -> Model:
    """`options` are settings for a real model. None means the adapter's default."""
    given = {key: value for key, value in options.items() if value is not None}
    if name in MOCKS:
        if given:
            raise ModelError(f"{name} takes no settings, but got {', '.join(sorted(given))}")
        return MOCKS[name]()
    if name == "llm":
        return LLMModel(**given)
    if name.startswith("ollama:") and name != "ollama:":
        return OllamaModel(name.removeprefix("ollama:"), **given)
    raise ModelError(f"unknown model '{name}'. Choose {', '.join(MOCKS)}, llm or ollama:<installed name>")
