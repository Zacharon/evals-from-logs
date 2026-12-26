# evals-from-logs

Turn chat logs, or the sessions of a coding agent, into tests for an AI model, then find out whether a change made it do better or worse on them, or just different. Worse fails CI.

**The problem.** You swap a model or edit a prompt and the pass rate moves from 71% to 69%. Did something break, or is that noise?

An AI agent wrote the code, the tests and the reviews under the owner's direction; [DIRECTION.md](DIRECTION.md) has the decisions and mistakes. Generated logs appear only where a page says **SYNTHETIC**.

**The result.** Four pairs of runs with real local models, on 60 tests drafted from public conversations. The gate blocked the two real changes and stayed quiet when nothing had changed:

<!-- models:start (written by scripts.build_public_demo) -->
| What changed | Tests passed | Broke / fixed | p-value (exact McNemar) | Gate says | Median time per reply |
|---|---|---|---|---|---|
| Swap gemma2:2b for the smaller qwen3:0.6b | 78.3% to 58.3% | 17 / 5 | p = 0.0169 | **Worse on these tests**, blocked | 17.4 s to 6.0 s |
| Tell gemma2:2b to "Answer in one short sentence." | 78.3% to 43.3% | 22 / 1 | p under 0.0001 | **Worse on these tests**, blocked | 17.4 s to 2.5 s |
| Nothing: qwen3:0.6b run twice | 58.3% to 58.3% | 0 / 0 | p = 1 | **No clear difference**, passes | 6.0 s to 5.6 s |
| Nothing: qwen3:0.6b twice with random sampling on | 63.3% to 60.0% | 6 / 4 | p = 0.7539 | **No clear difference**, passes | 6.0 s to 5.9 s |
<!-- models:end -->

"Broke" is a test that passed before and fails now. The last row fell 3.3 points with nothing changed but the random sampling; a gate that compares two pass rates would have blocked it. The predictions were [written first](docs/MODEL_COMPARISON_PLAN.md).

**"Worse" means worse on these tests.** An AI agent, not a person, read 15 of the failed one-sentence replies. Seven were bad. Eight were fine, such as "A carbon atom has 6 protons", but missed the words the test looks for. By that reading the change did hurt, and the tests overstate how much. In a blind read of 20 pairs the agent also preferred gemma2:2b, but 7 of 18 bad replies had passed. [Full comparison](docs/MODEL_COMPARISON.md).

See the result on one page: [hosted](https://Zacharon.github.io/evals-from-logs/), or open `docs/index.html`.

## Try it in two minutes

Python 3.11 or newer. No API key and no model needed:

```
pip install -r requirements.txt

# The comparison above, graded again from the committed replies
python -m scripts.compare_models

# One change through the gate. It exits 0 to pass, 1 to block, 2 if it cannot compare
python -m evals_from_logs gate --baseline reports/public/models/gemma2-2b.json \
  --current reports/public/models/qwen3-0.6b.json
```

With [Ollama](https://ollama.com) and an installed model, run the tests yourself:

```
python -m evals_from_logs run --suite reports/public/06_suite.json --model ollama:qwen3:0.6b --sample 10 --out runs/mine.json
```

If a run is cut off, repeat the command with `--resume`.

## Use it on your coding agent's sessions

`pip install .` in a virtual environment gives you the `evals-from-logs` command. Point it at Claude Code or Codex session files:

```
evals-from-logs sessions --input ~/.claude/projects/my-project    # or ~/.codex/sessions, or single files
evals-from-logs mine --input runs/sessions/agent_log.jsonl        # writes runs/agent_log/06_suite.json
```

To try it without your own data, use the made-up sessions in `tests/fixtures/sessions`. `sessions` writes two files:

- **`agent_log.jsonl`** holds each request with the agent's final reply, ready for `mine`.
- **`failure_candidates.json`** lists what went wrong: commands that failed, the same command failing again, and turns where you corrected the agent. It goes by exit codes and your own messages, not by what the agent said it did. Each entry names the session file and line, and the request it belongs to. They are candidates to check. A failing test run is often a normal step.

A line it does not recognise is counted and located, never guessed at. Emails, phone numbers, API keys and your account name are scrubbed by patterns before anything is written, so read both files before you share them.

The tests that `mine` drafts look at the reply, not at the work. They cannot tell whether the agent's code runs.

Expect to do some reviewing. In a trial on eight real requests, from private sessions that are not in this repository, `mine` drafted five tests and held four back as too weak. Three of the eight replies were empty, quoted an error or held personal data, and `mine` does not draft from those.

## How it works

1. **`mine`** reads a JSONL file of prompts and replies. It removes duplicates, scrubs the prompts and replies for strings that look like personal data, groups similar requests and drafts a test for each group. A test counts only after it has rejected five replies known to be bad: an empty one, the prompt repeated, a stock phrase, a refusal (unless a refusal is what it asks for) and an off-topic answer. The suite file shows the result for every test. A draft that accepts one is held back until a person fixes or accepts it. Three tests in the published suite are older than the off-topic check and still count. A run that includes one of them says so.
2. **`run`** asks a model every test and stores each reply with its time, tokens and settings, and for Ollama the exact model digest. Timeouts are retried up to 3 times. A test with no reply is an error, never a pass or a fail.
3. **`gate`** pairs the two runs test by test. It blocks when more tests broke than were fixed and chance does not explain the split (exact McNemar test, p below 0.05). It also blocks when any test on your must-pass list newly fails. It refuses runs made with different tests or a different grader, and files that contradict themselves.

[GATE.md](docs/GATE.md) explains the rule and shows how small a drop it can miss.

## Add it to your CI

```yaml
- run: >
    python -m evals_from_logs run --suite evals/suite.json --model llm --out current.json
- run: >
    python -m evals_from_logs gate --baseline evals/baseline.json --current current.json
    --must-pass evals/critical.txt --markdown "$GITHUB_STEP_SUMMARY"
```

`--model llm` talks to any chat-completions server; set `LLM_BASE_URL`, `LLM_MODEL` and, if needed, `LLM_API_KEY`. Commit a baseline run and replace it only when you accept a change. This repository's own [CI](.github/workflows/ci.yml) runs the gate on committed replies: two repeats and an improvement must pass, and a regression must be blocked.

## Are the tests any good?

Better than they were, but not to be trusted alone. In the first version, a reply that only repeated the question passed half of the public tests. Now 32 of 169 drafts are held back as too weak, and of the 137 that count:

- a repeated question passes none, by construction: a draft that passes one is held back
- a human answer to a different question passes 3.6%
- another person's answer to the same question, not checked for correctness, passes only 73.7%

So a pass rate here is not accuracy. [WEAK_TESTS.md](docs/WEAK_TESTS.md) has the method and the cost.

## Limits

- **No person has reviewed the tests.** They look for words, not truth.
- **Small models, small sample.** 60 of the 137 tests, on one desktop, with most replies cut off at 256 tokens. A true drop of 10 points would be missed about half the time or more. No hosted model was tested.
- **No production traffic.** The data is 300 crowdsourced conversations ([source and license](data/public/provenance.json)). Coverage is scored only on [SYNTHETIC logs](docs/SYNTHETIC_RESULTS.md).
- **Agent sessions are read on a best-effort basis.** Neither format is published, and only English corrections are recognised. [Details](docs/REFERENCE.md#agent-sessions).
- **Pattern scrubbing misses bare names, and `run` stores replies exactly as written.** Read both before you share them. `mine` copies the `id` and `source` of your log as they are, so don't put an email address or a customer's name in them.
- **Hundreds of records, English only.**

## More

[Reference](docs/REFERENCE.md): commands, file formats, model settings, all known limits. [Model comparison](docs/MODEL_COMPARISON.md) and [the predictions written before it](docs/MODEL_COMPARISON_PLAN.md). [Check record](docs/VERIFICATION.md). Run the checks with `python -m pytest`.

MIT licensed. The public sample is OpenAssistant oasst1, Apache-2.0.
