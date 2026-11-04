"""Optional live check of the LLM slot. Needs LLM_BASE_URL and LLM_MODEL. Not part of
the demo or the tests. It proves that the wire format works, and its score means
little: the model knows nothing about the fictional product.

Run: python scripts/live_smoke.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evals_from_logs.errors import EvalsError  # noqa: E402
from evals_from_logs.llm_drafter import make_llm_drafter  # noqa: E402
from evals_from_logs.logs import LogRecord  # noqa: E402
from evals_from_logs.models import LLMModel  # noqa: E402
from evals_from_logs.pipeline import mine  # noqa: E402
from evals_from_logs.suite import load_suite, run_suite  # noqa: E402

SUBSET = ("hw-01", "hw-17", "hw-23")
RECORDS = [
    LogRecord("a", "Can I get a refund?", "Unopened pouches can be refunded within 30 days of delivery."),
    LogRecord("b", "refund please", "We refund unopened pouches within 30 days of delivery."),
]


def main() -> int:
    try:
        model = LLMModel()
    except EvalsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    suite = load_suite(ROOT / "baseline" / "handwritten_suite.json")
    suite["tests"] = [t for t in suite["tests"] if t["id"] in SUBSET]
    result = run_suite(suite, model)
    print(f"run: passed {result['passed']} of {result['tests']}, errors {result['errors']}")
    for row in result["results"]:
        print(json.dumps({"id": row["id"], "passed": row["passed"], "response_start": row.get("response", "")[:100]}))
    rubric = mine(RECORDS, drafter=make_llm_drafter(model))["rubrics"]["clusters"][0]["rubric"]
    print(json.dumps({k: rubric[k] for k in ("drafted_by", "required_behaviour", "candidate_terms", "notes")}))
    return 1 if result["errors"] == result["tests"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
