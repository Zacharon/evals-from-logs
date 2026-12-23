# The gate: when it blocks a change, and why

`gate` takes two stored runs of the same tests, one from before a change and one from after. It answers one question: did this change make the model do worse on these tests, or is it only different?

"Worse" here always means that fewer of these tests pass. It is a statement about correct answers only as far as the tests are, and drafts that nobody has reviewed look for words, not truth. Read some of the broken tests before you call the model worse.

```
python -m evals_from_logs gate --baseline before.json --current after.json --must-pass critical.txt
```

## The rule

It blocks when either of these is true:

1. **The new run is worse.** More tests broke than were fixed, and the split is more uneven than chance explains (exact McNemar test, two-sided, p below 0.05).
2. **A must-pass test newly fails.** One is enough, whatever the totals say.

| Verdict | Meaning | Exit code |
|---|---|---|
| better | More tests were fixed than broke, beyond chance | 0 |
| no clear difference | The verdicts are the same, or chance could easily give the split | 0 |
| can't tell | Fewer than 6 tests changed, so no split could be convincing | 0 |
| worse | More tests broke than were fixed, beyond chance | 1 |
| must-pass test newly fails | Added to any verdict above | 1 |
| cannot compare | See below | 2 |

## Why it works this way

**Why not compare two pass rates?** If 5 tests break and 5 others get fixed, the rate does not move, but five things got worse. If the rate drops by one test, that may be noise. The gate pairs each test with itself, so it sees both, and it lists which tests broke.

**Why McNemar?** A test that gave the same verdict twice says nothing about which run is better. Only the changed ones do. If the change did nothing, each changed test was as likely to break as to be fixed, like a fair coin. The p-value is the chance of a split at least that uneven. It needs no approximation and no library.

**Why 6?** Five tests all breaking has p = 0.0625. Six has p = 0.031. Below six changed tests the answer can never be "worse", so the gate says "can't tell" instead of "no difference".

**Why does "can't tell" pass?** Blocking on it would stop most harmless changes, and people learn to ignore a gate like that. The must-pass list covers the few tests where a single failure matters.

**What is the interval for?** The 95% interval shows how large the change could be. It comes from resampling the tests 10,000 times with a fixed seed, keeping each test's two verdicts together. It does not decide anything. With few changed tests it can disagree slightly with the p-value, and the p-value wins.

**Why don't time and tokens block?** They are reported next to the verdict. How much slower is too slow depends on the product, and timings from a shared machine move on their own.

## What it can miss

A small drop needs many tests to see. This is the exact chance that the gate blocks for a given true drop:

<!-- power:start (written by scripts.gate_power) -->
All 137 tests of the public suite:

| True drop in pass rate | no other verdict changes | another 3% break and 3% get fixed by chance | another 8% break and 8% get fixed by chance |
|---|---|---|---|
| None (a false alarm) | 0% | 1% | 1% |
| 3 points | 23% | 14% | 8% |
| 5 points | 69% | 33% | 19% |
| 8 points | 97% | 66% | 41% |
| 10 points | 100% | 82% | 58% |
| 15 points | 100% | 98% | 88% |

The 60-test sample the stored model runs used:

| True drop in pass rate | no other verdict changes | another 3% break and 3% get fixed by chance | another 8% break and 8% get fixed by chance |
|---|---|---|---|
| None (a false alarm) | 0% | 0% | 1% |
| 3 points | 1% | 4% | 4% |
| 5 points | 8% | 10% | 8% |
| 8 points | 35% | 25% | 17% |
| 10 points | 56% | 38% | 25% |
| 15 points | 90% | 68% | 48% |
<!-- power:end -->

So a pass does not prove that nothing got worse. With 137 tests, a real drop of 3 to 5 points often gets through. With 60, even a drop of 10 points gets through about half the time. More tests or a must-pass list are the two ways to catch more. The table treats tests as independent. Tests on the same topic tend to break together, which makes both misses and false alarms more likely than it says.

## When it refuses to compare

It exits 2, and says what to do, when:

- the prompts or rubrics differ between the runs (each run stores a SHA256 fingerprint of them)
- the runs were graded by different versions of the grader
- either file was written before runs carried a fingerprint
- either run has a test with a model error, so it is not finished
- a verdict disagrees with its own checks, a check has no name, a total or the pass rate disagrees with the results, or a key appears twice in one object
- the settings, times or token counts are not in the form the report prints, or a number is NaN or infinite
- the must-pass list names a test that is not in the runs, names none at all, or `--must-pass` is empty (an unset variable in a script), since each would protect nothing
- the summary file cannot be written, or is one of the files being read
- nobody is left to read the verdict, because the output pipe was closed

Exit code 1 only ever means "blocked". An unexpected crash prints its traceback and exits 2 as well.

The check for contradictions catches a file that was cut short, merged badly or edited in one place. It is not proof against a careful forgery. `scripts.compare_models` shows the stronger check: it grades every stored reply again.

The fingerprint covers what decides a verdict: prompt, required behaviour, required words and forbidden patterns. Editing a note or a weight does not change it. `GRADING_VERSION` in `rubrics.py` goes up when the grader's code changes a verdict, and a test fails if someone forgets.

## The must-pass list

One test id per line. `#` starts a comment. Only a test that passed before and fails now blocks. One that fails in both runs is reported, not blocked, because this change did not cause it.

## In CI

```yaml
- run: >
    python -m evals_from_logs gate --baseline evals/baseline.json --current current.json
    --must-pass evals/critical.txt --markdown "$GITHUB_STEP_SUMMARY"
```

`--markdown FILE` adds a short summary to that file: the verdict, both scores, time, tokens and the tests that broke. `--json` prints everything. This repository's own [CI](../.github/workflows/ci.yml) runs the gate on committed model runs. It checks that the same model run twice passes, that a better model passes and that a regression is blocked.

Replace the baseline only when a change is accepted. Moving it forward on every pass lets small drops add up unseen.
