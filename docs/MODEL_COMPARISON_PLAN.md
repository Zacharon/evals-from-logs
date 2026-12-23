# Model comparison: what was decided before any model ran

Written and committed before any suite prompt was sent to a model. The results are in [MODEL_COMPARISON.md](MODEL_COMPARISON.md), whatever they turned out to be. This file is not edited afterwards.

## Question

Can the 137 public tests that count tell a stronger model from a weaker one, and does the gate stay quiet when nothing changed?

## Runs

All local, through Ollama, on one desktop with a 4 GB graphics card. The limit is 256 output tokens, the context is 4,096 tokens and hidden reasoning is off.

| File | Model | Change |
|---|---|---|
| `gemma2-2b.json` | gemma2:2b | Baseline. No system prompt, temperature 0, seed 0 |
| `qwen3-0.6b.json` | qwen3:0.6b | Same settings, smaller model |
| `gemma2-2b-short.json` | gemma2:2b | System prompt: "Answer in one short sentence." A change someone might make to save tokens |
| `qwen3-0.6b-repeat.json` | qwen3:0.6b | Nothing changed. The same run again |
| `qwen3-0.6b-warm-1.json`, `qwen3-0.6b-warm-2.json` | qwen3:0.6b | Temperature 0.7, seeds 1 and 2. The same model with random sampling on |

Five tests are timed first. If a full run would take more than 45 minutes, every run uses the same fixed random sample of 60 tests (`--sample 60`, seed 0) instead. gemma3:4b is also installed, but it runs at about 7 tokens a second here, so it is left out.

## What counts as success

1. **The suite can tell models apart.** gemma2:2b has over four times the parameters of qwen3:0.6b. With gemma2:2b as the baseline, the gate should call qwen3:0.6b worse and block it. If it does not, the suite is too weak to choose between these models, and the README will say so.
2. **The gate does not raise a false alarm.** It must not call the repeat run worse, nor call the second random-sampling run worse than the first.

## Predictions

- gemma2:2b passes about 70%, close to the 73.7% that human answers get. qwen3:0.6b passes about 55%.
- The short-answer change is called worse. This is the one to look at hard. The tests look for words from a longer reply, so a short right answer can fail. If that happens, the gate has caught a change in length, not a drop in quality.
- The repeat run at temperature 0 changes fewer than 6 verdicts.

## Reading the replies

A pass rate alone does not say whether the suite is right, so an AI reviewer reads a sample:

- 20 tests are picked at random (seed 0) from the tests that ran. For each, the gemma2:2b and qwen3:0.6b replies are shown in random order without the model name or the test verdict. Each reply is marked acceptable or not, and the better one is chosen, or a tie.
- 15 failed gemma2:2b replies and 15 failed short replies are picked at random (seed 0). Each is marked as a real mistake by the model or a weak test.

This is an AI review by the agent that built the tool. It is not a human review and not independent.
