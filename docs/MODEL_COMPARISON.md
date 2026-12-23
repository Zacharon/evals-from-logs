# Model comparison

Real local models on the public tests, compared with the gate. The questions, the pass criteria and the predictions were [committed first](MODEL_COMPARISON_PLAN.md).

## Result

<!-- models:start (written by scripts.build_public_demo) -->
| What changed | Tests passed | Broke / fixed | p-value (exact McNemar) | Gate says | Median time per reply |
|---|---|---|---|---|---|
| Swap gemma2:2b for the smaller qwen3:0.6b | 78.3% to 58.3% | 17 / 5 | p = 0.0169 | **Worse on these tests**, blocked | 17.4 s to 6.0 s |
| Tell gemma2:2b to "Answer in one short sentence." | 78.3% to 43.3% | 22 / 1 | p under 0.0001 | **Worse on these tests**, blocked | 17.4 s to 2.5 s |
| Nothing: qwen3:0.6b run twice | 58.3% to 58.3% | 0 / 0 | p = 1 | **No clear difference**, passes | 6.0 s to 5.6 s |
| Nothing: qwen3:0.6b twice with random sampling on | 63.3% to 60.0% | 6 / 4 | p = 0.7539 | **No clear difference**, passes | 6.0 s to 5.9 s |
<!-- models:end -->

`python -m scripts.compare_models` prints this table again from the committed replies in `reports/public/models/`. It grades every reply again and stops if any verdict differs from the stored one.

- **The gate caught both real changes.** Swapping in the smaller model and asking for one-sentence answers both passed clearly fewer tests, and both were blocked. That is what "worse" means in this table: worse on these tests.
- **It stayed quiet twice when nothing had changed.** At temperature 0 the repeat gave the same 60 replies, word for word. With random sampling on, 10 verdicts moved and the pass rate fell 3.3 points with nothing else changed. The gate called that no clear difference. This repository's old gate compared two pass rates and blocked any drop, so it would have blocked that one.
- **The tests are the weak part.** An AI review found that many failed replies were fine, and that many bad replies had passed. Details are below.

## Against the plan

| Written before the runs | What happened |
|---|---|
| The gate calls qwen3:0.6b worse than gemma2:2b and blocks it | Yes. 17 tests broke and 5 were fixed, p = 0.017. The drop is 20 points, 95% interval 5 to 35 |
| The gate does not call the repeat run worse | Yes. No verdict changed |
| The gate does not call the second random-sampling run worse than the first | Yes. 6 tests broke and 4 were fixed, p = 0.75 |
| The one-sentence change is called worse, perhaps only because of length | Yes. 22 broke and 1 was fixed. Length explains part of it, not all |
| The repeat run changes fewer than 6 verdicts | Yes. 0 changed |
| gemma2:2b passes about 70% | 78.3% (47 of 60) |
| qwen3:0.6b passes about 55% | 58.3% (35 of 60) |

## What a pass rate would have hidden

78.3% to 58.3% looks like 12 tests lost. In fact 22 verdicts moved: 17 tests broke and 5 started to pass. At least two of those five are bad replies. In c088-t1 qwen3:0.6b repeats made-up imports until it runs out of tokens. In c138-t1 its pattern matches nothing. Both contain the words the test looks for.

## AI review: does the gate agree with a reader?

**This review was done by the AI agent that built the tool. It is not a human review and not independent.** It read 20 random pairs of replies in random order, without the model name or the test verdict, and wrote its marks down before the names were revealed.

- gemma2:2b was acceptable in 14 of 20, qwen3:0.6b in 8 of 20.
- gemma2:2b was the better reply in 12, qwen3:0.6b in 2, and 6 were ties. So the reader and the gate point the same way.
- Reply by reply, the tests are much weaker. They agreed with the reader on 31 of 40 replies. **7 of the 18 bad replies passed**, and 2 of the 22 good ones failed.

The blinding was weak: the two models write differently, one reply gives its own name, and the agent already knew both pass rates. A reply was not marked down only for being cut off.

<details><summary>All 20 pairs</summary>

| Test | gemma2:2b: reviewer / test | qwen3:0.6b: reviewer / test | Better reply | Why |
|---|---|---|---|---|
| c002-t2 | good / pass | good / pass | tie | Both explain the code. Neither spots the bugs |
| c008-t1 | good / pass | good / pass | tie | Both introduce themselves |
| c010-t2 | bad / fail | bad / fail | gemma2:2b | Both miss that the question is about the game |
| c024-t1 | good / pass | bad / pass | gemma2:2b | gemma2 works, with a slightly uneven shuffle. qwen3 does not compile |
| c032-t1 | good / pass | good / fail | tie | gemma2 asks which boarding is meant. qwen3 assumes a plane |
| c036-t1 | good / pass | bad / fail | gemma2:2b | qwen3 puts the Champs-Elysees in Toulouse and Lille |
| c039-t1 | good / fail | bad / fail | gemma2:2b | gemma2's first pick is real, two later authors are wrong. qwen3 invents a book |
| c043-t1 | bad / pass | good / pass | qwen3:0.6b | gemma2 leaves out NOPASSWD, which was the question |
| c048-t1 | good / pass | good / pass | gemma2:2b | Both name real industries. qwen3 mostly describes AI helping them |
| c049-t1 | good / pass | bad / fail | gemma2:2b | qwen3 invents a telecom platform |
| c058-t1 | good / pass | bad / fail | gemma2:2b | qwen3 invents years and cast members |
| c064-t1 | bad / pass | bad / pass | tie | Neither gives a line against the Vienna Gambit |
| c065-t1 | good / pass | good / pass | gemma2:2b | gemma2 reaches the form fields before the limit |
| c067-t1 | good / pass | bad / fail | gemma2:2b | qwen3's projects make no sense |
| c088-t1 | bad / fail | bad / pass | tie | Both repeat made-up imports until the limit |
| c102-t1 | good / pass | bad / fail | gemma2:2b | qwen3 repeats "the wild, the wild, and the wild" |
| c124-t1 | bad / fail | good / pass | qwen3:0.6b | gemma2 will not name an air quality level. qwen3 gives ranges, loosely labelled |
| c132-t1 | good / pass | bad / pass | gemma2:2b | qwen3 names a series that does not exist |
| c134-t1 | good / pass | good / pass | gemma2:2b | Both cover the basics. gemma2 is more specific |
| c138-t1 | bad / fail | bad / pass | tie | Neither pattern matches a GraphQL query |

</details>

## AI review: real mistakes or weak tests?

The plan was to read 15 failed gemma2:2b replies. Only 13 failed, so all 13 were read. **8 of the 13 look like weak tests**, not model mistakes.

| Test | Judged | Why |
|---|---|---|
| c010-t2 | Real mistake | Misreads the question |
| c088-t1 | Real mistake | Repeats made-up imports |
| c107-t1 | Real mistake | Never says whether the drive fits, and gives a made-up reason |
| c124-t1 | Real mistake | Will not name an air quality level |
| c138-t1 | Real mistake | The pattern runs on and matches nothing |
| c027-t1 | Weak test | A good answer about AI safety. The test wants NATO and treaty words |
| c029-t1 | Weak test | "6 protons" is right. The test wants history words such as Lavoisier |
| c035-t1 | Weak test | One "can't speak to" phrase was read as a refusal |
| c039-t1 | Weak test | The test wants the names from one particular book |
| c059-t1 | Weak test | A plausible answer in other words |
| c110-t1 | Weak test | Says honestly that it cannot make an image and gives steps. The test wanted no refusal |
| c133-t1 | Weak test | A fine vampire story. The test wants another story's words |
| c141-t1 | Weak test | The test wants Spanish words because its logged reply was in Spanish |

The cause is the same in most: 136 of the 137 tests take their words from a single logged reply, so they reward sounding like that reply.

## AI review: is a short answer a worse answer?

The gate blocked "Answer in one short sentence" more firmly than the smaller model: 22 tests broke, 1 was fixed. It cut output from 14,348 tokens to 2,557 and the median reply from 17.4 to 2.5 seconds. Part of that verdict is only about length. Of 15 random failed replies, **7 are real mistakes and 8 are weak tests**.

| Test | Judged | Why |
|---|---|---|
| c006-t1 | Real mistake | Asked for profits before and after, a method and the effect on staff. Got one sentence |
| c017-t1 | Real mistake | Restates the question as the answer |
| c041-t1 | Real mistake | Asked for 10 ideas, gives none |
| c049-t1 | Real mistake | Praises an AI company. The question was about a blood disease |
| c064-t1 | Real mistake | 1... c5 is not a reply to the Vienna Gambit |
| c088-t1 | Real mistake | Repeats made-up imports |
| c107-t1 | Real mistake | Says the limit is 8 mm, so 3.58 mm will not fit |
| c012-t2 | Weak test | Gives three usable clues |
| c029-t1 | Weak test | "A carbon atom has 6 protons" |
| c032-t1 | Weak test | Sensible steps for boarding a ship |
| c039-t1 | Weak test | Recommends "The Things They Carried", a well-known fit |
| c059-t1 | Weak test | "Your hat would likely fly off" |
| c090-t1 | Weak test | Names Rocket, a real Rust web framework |
| c092-t1 | Weak test | A fair one-sentence reason |
| c110-t1 | Weak test | Says it cannot make images and gives a labelled placeholder |

Nine of these 15 passed before the change. Of those nine, 5 are real losses and 4 are weak tests. So by the agent's reading the change did hurt, and the 35-point drop overstates how much. Someone who wants short answers needs tests written for short answers.

## What this does and does not show

- The suite can separate two models that are far apart. It says nothing about models that are close: with 60 tests, a true drop of 10 points is [missed about half the time or more](GATE.md).
- A pass rate here is not accuracy. Use the direction of a change, then read the tests that broke.
- One machine, one sample of 60 tests, small models. No hosted model was tested.

## How the runs were made

- Ollama 0.34.2 on a desktop with a GTX 770 (4 GB). gemma2:2b digest `8ccf136fdd52`, qwen3:0.6b digest `7df6b6e09427`. 256 output tokens, 4,096 context, hidden reasoning off. Each file holds its exact settings, digest, time and tokens per test.
- **60 tests, not 137.** The first gemma2:2b run on all 137 was on course for about 73 minutes. The plan's limit is 45, so it was stopped after 30 tests and every run uses the same fixed sample of 60. No verdict was read before that decision, and those replies are not used.
- **One dead start.** The first try at 60 tests got no replies because the Ollama server had hung. The runs were moved to a freshly started server.
- **Most long replies are cut off** at 256 tokens: 53 of 60 for gemma2:2b and 40 of 60 for qwen3:0.6b, against 3 of 60 when asked for one sentence. Both models had the same limit.
- **Graded twice.** The refusal check was fixed after the runs, so the saved replies were graded again with grader version 2. No pass or fail changed.
- **Times are rough.** Other work was running on the machine and another program held part of the graphics memory. The time for a failed attempt is not counted. Compare tokens, not seconds.

| Run | Passed | Errors | Median time | 95th percentile | Tokens in | Tokens out | Cut off |
|---|---|---|---|---|---|---|---|
| `gemma2-2b.json` | 47 of 60 (78.3%) | 0 | 17.4 s | 52.7 s | 2,648 | 14,348 | 53 |
| `qwen3-0.6b.json` | 35 of 60 (58.3%) | 0 | 6.0 s | 14.7 s | 2,997 | 12,935 | 40 |
| `gemma2-2b-short.json` | 26 of 60 (43.3%) | 0 | 2.5 s | 38.4 s | 3,308 | 2,557 | 3 |
| `qwen3-0.6b-repeat.json` | 35 of 60 (58.3%) | 0 | 5.6 s | 14.6 s | 2,997 | 12,935 | 40 |
| `qwen3-0.6b-warm-1.json` | 38 of 60 (63.3%) | 0 | 6.0 s | 16.3 s | 2,997 | 13,154 | 43 |
| `qwen3-0.6b-warm-2.json` | 36 of 60 (60.0%) | 0 | 5.9 s | 14.3 s | 2,997 | 12,867 | 40 |

## Licenses

The prompts come from OpenAssistant oasst1 (Apache-2.0). qwen3:0.6b is Apache-2.0. The Gemma terms say Google claims no rights in what the model writes. The replies are model output, kept as evidence, and some are wrong or made up.
