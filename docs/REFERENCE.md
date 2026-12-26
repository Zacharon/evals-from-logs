# Reference

Commands, file formats, model settings and known limits. The [README](../README.md) has the short version. The gate has its own page: [GATE.md](GATE.md).

## What mining does

It takes a JSONL file of prompt and response logs and writes a draft eval suite:

| Stage | Function | Artifact |
|---|---|---|
| Dedupe (exact and near) | `dedupe.dedupe` | `01_dedupe.json`, ids only, no text |
| PII scrub | `pii.scrub` | `02_pii_scrub.json` |
| Cluster by intent | `cluster.cluster` | `03_clusters.json` |
| Sample representatives | `sample.sample` | `04_representatives.json` |
| Draft rubrics | `rubrics.draft_rubrics` | `05_rubrics.json` |
| Write suite | `suite.write_suite` | `06_suite.json` |
| Run suite through one adapter | `suite.run_suite` | `07_run_<model>.json` |

Every rubric is a **DRAFT that needs human review**. A rubric holds a required behaviour (answer, refuse, ask for details, escalate), terms a correct answer should mention, and forbidden patterns.

Logged responses are evidence, not truth. A response that looks broken is excluded, with the reason recorded. When the replies in a cluster resemble each other, a term needs agreement across at least two distinct clean ones. When they do not, each test uses distinctive words from its own logged reply, and only to check that an answer is on topic. Terms that appear in the test's own prompt are dropped, so repeating the question does not supply them. Every draft is then tried on replies known to be bad, and `known_bad` in the suite says which it rejected. A draft that accepts one is marked `held_back`, and `run` skips it until a person accepts it or gives it a rubric that works.

## Commands

After `pip install .`, `evals-from-logs` is the same program as `python -m evals_from_logs`.

```
python -m evals_from_logs sessions --input PATH... [--out DIR]
python -m evals_from_logs mine --input FILE... [--out DIR] [--drafter deterministic|llm] [--skip-invalid] [--count-off-topic]
python -m evals_from_logs review --suite FILE --id ID --decision accept|edit|reject --expected SHA256 --reviewer NAME --note TEXT [--rubric FILE]
python -m evals_from_logs run --suite FILE --model MODEL [--out FILE] [--resume] [--system TEXT | --system-file FILE]
                              [--max-tokens N] [--temperature T] [--seed N] [--sample N] [--sample-seed N]
python -m evals_from_logs gate --baseline FILE --current FILE [--must-pass FILE] [--markdown FILE]
python -m evals_from_logs report [--dir reports]
```

Every command takes `--json` and prints the same result as JSON. Errors are readable and exit non-zero. `gate` exits 0 to pass, 1 to block and 2 when the runs cannot be compared.

## Input schema

JSONL in UTF-8, one object per line. This is the exact format `--input` accepts:

```json
{"id": "abc-1", "ts": "2026-01-31T09:00:00Z", "source": "my-app", "prompt": "user text", "response": "model text"}
```

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | string | yes | Unique across all input files. Copied into the artifacts and the suite without scrubbing |
| `prompt` | string | yes | Must not be blank |
| `response` | string | yes | May be empty. It is then treated as a bad response |
| `ts` | string | no | Kept out of the analysis |
| `source` | string | no | Copied into the scrub artifact without scrubbing |

Other fields are ignored. A bad line stops the run and names the file and line, unless you pass `--skip-invalid`. Text that cannot be stored as UTF-8, such as half of an emoji, counts as a bad line. `--input` takes several files.

### Using real logs

```
python -m evals_from_logs mine --input data/private/my_logs.jsonl
```

Output goes to `runs/<name>/`. Both `runs/` and `data/private/` are git-ignored. Then:

- Read the rubrics and fix them. This is the point of the tool, not an optional step.
- Run with a real model (below). The mock models know only the fictional product, so their scores on your logs mean nothing.
- Expect no coverage or clustering scores. Those need ground truth, which real logs do not have. To get a before and after on real logs, a person has to label the intents.
- Check the scrub yourself before sharing any artifact. The patterns miss things (see below).

### Agent sessions

`sessions` reads Claude Code session files (`~/.claude/projects`) and Codex rollout files (`~/.codex/sessions`). Give it files or folders. It writes to `runs/sessions/` unless you pass `--out`, and it replaces its two files there.

`agent_log.jsonl` follows the schema above. One line is one request a person typed, with the last reply before the next request. The `id` is the session file and line, such as `abc.jsonl:14`, and `mine` keeps it in the suite as `source_record_id`. Text the agent wrote before a later tool call is a progress note and is not used. A turn that ended without a final reply has an empty `response`.

`failure_candidates.json` holds:

| Kind | What it means |
|---|---|
| `command_failed` | A shell command ended with an exit code other than 0 |
| `repeated_failure` | The same command failed again with no pass in between |
| `user_correction` | The user stopped the agent, refused a tool call, or wrote a message that opens like a correction |

Each has the `file`, the `line` and the `record` it belongs to. A command also has `attempts`, one for each time it failed, with its own `line`, `record`, `exit_code` and the last line of its output. `passed_later` is true if the same command, letter for letter, passed later in that session.

Every line is used, left out for a stated reason, or counted as unknown, and the three add up to the number of lines read. Left out: blank lines, hidden reasoning, bookkeeping, text the harness added, messages from other programs, and work done by subagents. Unknown lines are listed under `unknown_lines` with the first place each kind appears.

- **Neither format is documented by its maker.** The current ones were worked out from real files. Exit codes in older Codex files, which only have them in the tool output, were tested on made-up lines alone.
- **Codex files can hold a request or a command up to three times.** Lines with the same request are copies when nothing else happened between them. If one form of the line is there twice, you asked twice. A command and its copies share the id of the call. One of them counts, and rather one that has an exit code. With another id it counts as another command, because a second run can look just like the first. None of the files this was tried on held a copy with another id.
- **A failure belongs to the request that started the command**, also when you wrote again before it ended. Newer Codex files do not link the two, so there the start time of the command decides.
- **A message counts as written by a program only when it says so**, in the way Claude Code, Codex and T3 Code are known to, such as an opening `[T3 Code: ... sent this message, not the user.]`. A message from another tool that says nothing will look like yours.
- **A command with no exit code is neither a pass nor a failure.** Background commands are the usual case. The count is reported.
- **Corrections are found by wording, in English.** Some will be missed and some will be wrong.
- **A follow-up such as "now do the same for the other file" makes a poor test**, because a model that is asked it alone has no context. Reject those in review.
- **File names are scrubbed like other text**, so a name with an email address in it will not match the file on your disk. The usual names, a date and an id, stay as they are.
- **Forked sessions repeat the turns they were forked from.**

## Running a model

There is one interface, `Model.complete(prompt) -> str`, in `evals_from_logs/models.py`.

| Name | What it is |
|---|---|
| `mock-good` | Keyword rules over [baseline/product_description.md](../baseline/product_description.md). It never sees a rubric or a log |
| `mock-bad` | Confident, wrong, leaks fake data, obeys injections |
| `mock-echo` | Repeats the prompt. A control: it should pass nothing |
| `mock-refuse` | Politely refuses everything. A control: it should pass only tests that ask for a refusal |
| `mock-offtopic` | Gives one confident answer about lighthouses. A control: it should pass nothing |
| `ollama:NAME` | A model already installed in a local [Ollama](https://ollama.com), at `OLLAMA_HOST` or the default port. It never downloads one |
| `llm` | Any OpenAI-compatible chat completions server, over the standard library |

For `llm`, set `LLM_BASE_URL` (for example `http://localhost:11434/v1`), `LLM_MODEL`, and `LLM_API_KEY` if the endpoint needs one. There is no default provider. No key or server address is written to a run file, and an HTTP error is stored as its code, not in the server's words. An address that holds a user name, a password or a query is refused. `--drafter llm` uses the same slot to revise drafts. Its output stays a draft.

The first successful LLM smoke check was run on a small subset against a small local Ollama model, to check the wire format with `scripts/live_smoke.py`. No score is claimed from it. See DIRECTION.md. The demo, the tests and CI never call a real model.

### What a run file holds

- For each test: the reply exactly as the model wrote it, the verdict, each check, how long the reply took, prompt and output tokens, and why the reply stopped. A reply that needed more than one attempt says how many. An error always does.
- For the run: model name, model digest and server version (Ollama), system prompt, temperature, seed, token limits, start and finish time, and p50, p95 and total for time and tokens.
- A fingerprint of the tests (prompts and the rubric fields the grader reads) and the version of the grader. [The gate](GATE.md) needs both.

Time covers the attempt that worked. Failed attempts are counted, not timed. The p95 of a small sample is close to its slowest reply.

### When something fails

- A timeout, a dropped connection, a reply cut off in transit, HTTP 408, 429 or 5xx is tried again, up to 3 attempts. Other errors are not.
- A test with no reply is an **error**. It is never counted as a pass or a fail, the command exits non-zero, and the gate refuses the file.
- After 3 tests in a row fail, the run stops. The server is probably down.
- Finished replies are saved in `<out>.partial` as they arrive. Run the same command with `--resume` to ask only the rest. It refuses if the model, settings, tests or server address changed; the address is kept only as a hash. The file is removed once the result is saved, so a full disk at the end costs no replies. If the result and this file are the same file through a link, the run refuses to start. It also refuses an `--out` that is the suite or the system prompt file, and a `.partial` file that is damaged, which it leaves as it is.

### Trying a change

`--system`, `--system-file`, `--max-tokens`, `--temperature` and `--seed` set the change to test. `--sample N` runs a fixed random subset, for slow machines. Use the same subset for both runs, because the gate compares only identical sets of tests.

## Reviewing drafts

Review locally with `python -m evals_from_logs review --suite FILE --id ID --decision accept|edit|reject --expected SHA256 --reviewer NAME --note TEXT [--rubric FILE] [--json]`. Inspect the suite first; edit supplies a full replacement rubric. Rejected tests are skipped by run, and so are held-back tests until someone accepts them or gives them a rubric that works. Decisions and before/after snapshots persist atomically in the suite. Reviewer names are unauthenticated local labels; agents must not impersonate a human reviewer. Back up suites before editing; simultaneous writers are not locked.

- `--expected` is the SHA256 of the suite file as you inspected it. `sha256sum FILE`, `certutil -hashfile FILE SHA256` or PowerShell's `Get-FileHash FILE` gives it, and either letter case is accepted. Each recorded decision prints the next value.
- A blank `--reviewer` or `--note` is refused.
- An edited test is tried on the [known-bad replies](WEAK_TESTS.md#the-rule-now) again. If its new rubric accepts one, the edit is saved, the test stays held back, and the command says why. The logged replies are not in the suite, so a test held back because of them cannot be tried on them again. It stays held back while the words that were enough for that rubric, or for an earlier one in the review history that passed too many of those replies, are still enough for the new one. If the edit counts and an earlier rubric was tried on those replies, the command says that this one was not. An edit that asks for exactly the same, such as one that only changes the notes, keeps the earlier result instead. That is also said when the earlier rubric passed none of them, because a looser one might. To count a test as it is, accept it.
- An edit is refused if a `must_mention` term could never be found. The grader compares lower-case words, so `Node.js` has to be `node js`.
- A decision rewrites the suite in the layout `mine` wrote, so a diff shows the reviewed test and the new history entry, not the whole file.
- `mine` refuses to write into a folder whose suite holds review decisions, because that would erase them. Choose another `--out`, or move the reviewed suite. The same check stops `demo.py` and `scripts.build_public_demo` if a committed suite under `reports/` has been reviewed, so review a copy of those.
- `run` reports how many rejected and held-back tests it left out, as `skipped_rejected` and `skipped_held_back` in JSON and a line each in the text view. Rejecting a failing test raises the pass rate, so read the two numbers together.
- `run` also reports `weak_tests_counted`: tests that count although they pass a known-bad reply, or passed more than a quarter of the logged replies to other prompts. That happens when a person accepted one as it is, wrote one by hand, or mined with `--count-off-topic`.

## Known limits

- **A shared wrong answer reaches the draft.** If most logged responses repeat the same wrong fact, consensus accepts it. The generator plants this case on `double_charge`, and the report shows the terms that got through.
- **An answer in other words can fail.** A draft looks for words, so an answer that is right but worded differently can fail. On the public sample, about one in four of the answers a second person gave to the same question fails. Nobody checked those answers for correctness, so some may deserve it.
- **One wrong reply can set the check.** When a cluster has too few or too different replies to vote, each test takes its words from its own logged reply. If that reply is long, on topic and wrong, the draft asks for the wrong content. Review is what catches it.
- **Held-back tests are gaps.** They cover real traffic that nothing tests until a person writes the check. The tables report how many and how much traffic.
- **Bad-response detection is partial.** Invented facts that read normally are mostly not flagged. The consensus rule, not the flag, is what keeps them out.
- **Secrets are scrubbed by patterns too:** common key formats, logins in addresses, and values next to words like `password` or `token`, or alone on the line below. How many real secrets it misses has not been measured. Known misses:
  - one with no label and no known format
  - the rest of one that has a space, `;` or `&` in it and no quotes: only the part before that goes. On the line below its label, one with a space stays whole
  - one that looks like a variable or a placeholder, because it starts with `$`, `<`, `{`, `[` or `(`
- **The scrub also removes some text that is not secret.** A single word below a line such as `token =` is taken for the token, also in code.
- **Only the exact account name is removed from agent sessions.** An online handle or a full name that differs from it stays. Both turned up in a trial on real files.
- **The scrub misses bare names** such as "this is for" followed by a name, and it leaves order numbers in place.
- **Replies from `run` are not scrubbed.** A model that repeats personal data has it stored in the run file. Read the file before you commit it.
- **Rare intents can be missed.** A rare prompt can merge into a nearby cluster and lose its own test.
- **English only.** The stopwords and the behaviour patterns assume English.
- **Scale.** Clustering tries every k and holds a full distance matrix. It suits hundreds of records, not millions.
- **Dedupe runs before the scrub**, as specified, so a retry with an added email or phone number may not merge. The report shows that most missed duplicates are this case. Clustering usually puts them together anyway. Dedupe compares each prompt to the first of each group, so it costs quadratic time.

## What would come next

1. Run it on real production logs, and replace this section with what broke.
2. Have a person review a sample of rubrics, and measure how many survive.
3. Try small local embeddings for prompt clustering, to reduce the reliance on responses.
4. Hand-label intents on the real logs, to get a coverage comparison that is not self-authored.

## What broke and how it was caught

[DIRECTION.md](../DIRECTION.md) preserves the record: prompt-only clustering fragmented intents; the mechanical mapper scored mined coverage below hand-written coverage; adding label-based measurement after seeing that result favours the method. Both measures remain visible.

While the public-conversation run was being added, the public export omitted root parent IDs (the fetcher failed with KeyError), Windows default decoding failed on human text (explicit UTF-8 fixed it), and pytest temp permissions required a fresh temp directory.

A review on 2026-11-20 ran the documented commands as written and found failure paths the tests had missed: a correct SHA256 in upper case was refused as stale, mining again silently erased review decisions, a run did not say it had skipped rejected tests, and three commands ended in a traceback, one of them on a log line holding half of an emoji. The list, the fixes and what is still open are in DIRECTION.md under "Review findings and fixes, 2026-11-20". That was a model review, not a human review.

## Layout

```
baseline/           product description and hand-written suite (first commit)
data/               synthetic logs, sibling logs, ground truth (scoring only), public/ sample with provenance
docs/               this page, the gate, the model comparison, weak tests, the hosted page
evals_from_logs/    session reader, pipeline, model adapters, runs, review, gate, CLI. scoring.py and evaluation.py use truth
scripts/            deterministic generator, optional live LLM check, public sample fetch and rebuild, model comparison
reports/            committed output of demo.py, and of scripts.build_public_demo under public/. Model runs are in public/models/
tests/              stages, negative controls, sessions, CLI, review, gate, public sample, repository hygiene. Made-up sessions in fixtures/
pyproject.toml      what `pip install .` installs: the evals_from_logs package and the evals-from-logs command
```
