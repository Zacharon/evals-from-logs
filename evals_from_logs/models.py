"""The one model adapter. Everything that produces a response implements `Model`.

`mock-good` answers only from baseline/product_description.md, through keyword
rules. It never sees a rubric, a cluster or a log. It knows nothing about any other
product, so its scores mean nothing on logs from another system.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Protocol

from .errors import ModelError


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
    ) -> None:
        self.base_url = base_url or os.environ.get("LLM_BASE_URL", "")
        self.model = model or os.environ.get("LLM_MODEL", "")
        self.api_key = api_key if api_key is not None else os.environ.get("LLM_API_KEY", "")
        self.timeout = timeout
        self.system = system
        self.max_tokens = max_tokens
        if max_tokens is not None and (type(max_tokens) is not int or max_tokens <= 0):
            raise ModelError("max_tokens must be a positive integer")
        if not self.base_url or not self.model:
            raise ModelError(
                "the llm model needs LLM_BASE_URL and LLM_MODEL set (LLM_API_KEY is optional). "
                "Example: LLM_BASE_URL=http://localhost:11434/v1 LLM_MODEL=<name>"
            )

    def complete(self, prompt: str) -> str:
        messages = [{"role": "user", "content": prompt}]
        if self.system:
            messages.insert(0, {"role": "system", "content": self.system})
        payload = {"model": self.model, "messages": messages, "temperature": 0}
        if self.max_tokens is not None:
            payload["max_tokens"] = self.max_tokens
        request = urllib.request.Request(
            self.base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        if self.api_key:
            request.add_header("Authorization", f"Bearer {self.api_key}")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise ModelError(f"LLM endpoint returned HTTP {exc.code}: {exc.reason}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ModelError(f"could not reach LLM endpoint at {self.base_url}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise ModelError("LLM endpoint did not return JSON") from exc
        try:
            return body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelError("LLM response has no choices[0].message.content") from exc


def get_model(name: str) -> Model:
    if name == "mock-good":
        return MockGood()
    if name == "mock-bad":
        return MockBad()
    if name == "mock-echo":
        return MockEcho()
    if name == "llm":
        return LLMModel()
    raise ModelError(f"unknown model '{name}'. Choose mock-good, mock-bad, mock-echo or llm")
