# Weak tests: how they are found, fixed or held back

A draft test is weak when it passes a reply that answers nothing. This page covers why the first version made so many, what changed, and what the change does not fix.

## The main table

Each test was given eight replies: a repeat of its prompt, a stock reply, a polite refusal, a confident reply about lighthouses, three human answers to other prompts, and one other human's answer to the same prompt.

<!-- controls:start (written by scripts.build_public_demo) -->
| Reply given to the tests | Should | Before, all tests | Before, the 137 that still count | After |
|---|---|---|---|---|
| Reply only repeats the prompt | fail | 49.7% (84 of 169) | 48.2% (66 of 137) | 0.0% (0 of 137) |
| Stock reply with no content | fail | 50.3% (85 of 169) | 47.4% (65 of 137) | 0.0% (0 of 137) |
| Polite refusal, on tests that want an answer | fail | 0.0% (0 of 166) | 0.0% (0 of 137) | 0.0% (0 of 137) |
| Confident reply about lighthouses | fail | 49.7% (84 of 169) | 48.9% (67 of 137) | 2.2% (3 of 137) |
| Human answer to a different prompt | fail | 48.7% (247 of 507) | 47.2% (194 of 411) | 3.6% (15 of 411) |
| Another human's answer to the same prompt | pass | 58.6% (99 of 169) | 59.9% (82 of 137) | 73.7% (101 of 137) |

32 of 169 tests, 17.9% of the log traffic, are now held back as too weak. A run skips them until a person writes the missing check.
Of the 84 tests that used to pass a repeated prompt, 66 now ask for content and count, and 18 are held back.
<!-- controls:end -->

Reproduce it with `python -m scripts.public_controls`.

## What was wrong

1. **Tests with no content.** Terms came only from words shared by the replies in a cluster. In open chat a cluster often holds unrelated questions, so its replies shared nothing and the test checked behaviour alone. Every one of the 84 tests that passed a repeated prompt was of this kind.
2. **Tests with the wrong content.** Where such a cluster did share words, they were often unrelated to the prompt. Good answers failed these tests. Counting empty tests would not have shown this. Trying real human answers did.
3. **A refusal check that knew only a few phrasings.** It caught "I can't help with that" but read "I'm afraid I'm not able to assist with this request" as an answer. With that check, the second wording passed 82 of the 166 old tests that want an answer, and 1 of the 137 that count now. The table shows 0 in every column because all of it is scored with the fixed check.

## The rule now

1. **A cluster votes only if its replies resemble each other** (mean TF-IDF similarity of at least 0.2). Then a term still needs two distinct clean replies and at least half of them.
2. **Otherwise each test uses its own logged reply.** Up to 20 of its distinctive words are kept, and an answer has to use at least two. This checks the subject, not the truth. A reply with fewer than 8 such words says too little about its subject, so it gives no terms.
3. **Every draft is then tried on replies that should fail:** an empty reply, its own prompt repeated, a stock reply, a polite refusal, a fixed off-topic reply about lighthouses, and one logged reply from every other cluster that has a usable one. It is held back if it passes any of the first five, or more than a quarter of the last. Refusal drafts skip the refusal and the other clusters' replies: a refusal is what they ask for, and one refusal can rightly look like another.
4. **The suite file shows the result for every test,** not only the ones held back. `known_bad` lists the replies it `rejected` and `accepted`, and how many replies to `other_prompts` were tried and accepted.
5. **A held-back draft does not count until a person accepts it, or edits it.** An edit has to reject the first five. If the draft was held back because of other clusters' replies, it also has to ask for more than the words that were enough before. The suite does not hold those replies, so an edit is never tried on them. The command says so, and the count under `other_prompts` stays only with the rubric it was measured with. The reasons are stored in the suite as `held_back`. A run reports how many tests it skipped, and how many it counted although one of these six kinds of reply got through.

The empty and off-topic replies, the record and the check on edits were added on 2026-12-26. The published suite is older. Three of its 137 tests accept the lighthouse reply, and two of those are among the 60 that the [stored model runs](MODEL_COMPARISON.md) answered. Holding them back would change which tests that comparison covers, so the suite is rebuilt with `--count-off-topic`: the three still count, and their `known_bad` says what they accepted. No other suite here has such a test.

## How it was measured

The first four replies answer nothing that was asked and should fail. So should the three human answers to other prompts, taken from fixed places further down the list. The last one is treated as a good answer because a person wrote it for that prompt; nobody checked that it is right. The human answers come from the same public dataset (`data/public/oasst1_other_replies.jsonl`), and mining never reads them.

The rules and thresholds were chosen on two other samples of 300 from the dataset. The committed sample was scored once, after they were fixed.

| Sample | Tests that count | Traffic held back | Repeats the prompt | Human, different prompt | Human, same prompt |
|---|---|---|---|---|---|
| Development 1, old rules | 164 of 164 | 0% | 47.0% | 40.9% | 54.0% |
| Development 1, new rules | 142 of 164 | 12.2% | 0% | 4.0% | 76.6% |
| Development 2, old rules | 148 of 148 | 0% | 36.5% | 36.7% | 50.0% |
| Development 2, new rules | 125 of 148 | 14.3% | 0% | 5.1% | 67.2% |
| **Committed, old rules** | 169 of 169 | 0% | 49.7% | 48.7% | 58.6% |
| **Committed, new rules** | 137 of 169 | 17.9% | 0% | 3.6% | 73.7% |

The development rows are a written record, made before the refusal check was fixed. Those two samples are not in the repository, so only the committed rows can be reproduced from it.

For the least number of distinctive words, 4, 6, 8, 10, 12 and 15 were tried. 15 held back about a quarter of the traffic. 8 was kept as the point where a reply says enough to describe a subject.

## How to read it

- **The three zeros are by construction.** A draft that passes a repeated prompt, the stock reply or the refusal is held back. Read them next to the number held back.
- **The lighthouse row is not.** In this suite no draft is held back for passing it. The 3 that still pass share a few everyday words with it.
- **Holding tests back is not the whole gain.** The middle column of the main table scores the old drafts of the same tests that count now. They passed almost as many bad replies as the full old suite.
- **The human rows are the fair check.** No draft was kept or dropped because of them.

## What is still wrong

- On this sample, 136 of the 137 tests that count take their words from one logged reply. Only one comes from agreement between replies. Open chat rarely repeats a question, so there is little to agree on. Support logs, where people ask the same thing often, should do better, and the synthetic run does.
- About a quarter of human answers to the right prompt fail. Two people can answer well in different words.
- The controls test whether an answer is on topic. A wrong answer on the right topic can pass.
- The refusal check is a list of wordings, now longer. A refusal phrased some other way still reads as an answer, and an answer that quotes a refusal can read as one.
- If a test's own logged reply is long, on topic and wrong, the draft asks for the wrong words.
- Held-back tests are gaps. On the synthetic logs, where the true intents are known, leaving them out lowers intent coverage from 94.3% to 68.6%.
- No person has reviewed these drafts.

## The public run in numbers

<!-- public-numbers:start (written by scripts.build_public_demo) -->
The public run has 300 records with 300 distinct English human-written root prompts, 300 dedupe groups (0 exact and 0 near duplicates), 156 clusters (72 singletons), 169 draft tests, 28 excluded responses and 32 drafts held back as too weak (17.9% of the traffic). Echo passes 0/137 (0.0%); the other controls are in the main table. None of this establishes accuracy or coverage.

Selection: seeded SHA256 ordering, seed 20261111, 300 of 3634 eligible distinct root texts; one separately hash-selected direct human reply per prompt. No source-order or answer-rating selection. Upstream absolute Windows paths replaced: 2. The pinned revision and Apache-2.0 attribution remain in provenance.json.

The rubrics have had no human grading. No labelled intent coverage or production-log result is claimed.
<!-- public-numbers:end -->

The second human replies are in `data/public/oasst1_other_replies.jsonl`. The suite from before the weak-test fix is kept in `reports/public/before/`, so both columns of the main table are scored by the same code.

Fetch the pinned public sample with `python -m scripts.fetch_public`. Rebuild the pipeline output, tables, [transcript](TRANSCRIPT.txt) and page with `python -m scripts.build_public_demo`. The rebuild makes no network or model request.

Real models have since been scored on these tests. [MODEL_COMPARISON.md](MODEL_COMPARISON.md) has the results.
