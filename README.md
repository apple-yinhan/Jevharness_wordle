# JevHarness for Wordle

## Layout

```
wordle_env/        game rules, word lists + splits, trusted JevHarness adapter
baselines/         rule-based baselines (no models)
  entropy_solver.py   greedy max-entropy solver  -> strong rule-based baseline
  llm_solver.py       local Ollama model queried on every turn
  optimal_tree.py     replays a Wordle-master decision tree (NOT mean-optimal, see below)
harnesses/         PipelineSpec JSON harnesses
tests/             pytest unit tests + adapter smoke test
data/              answers.txt (2315), allowed.txt (12972), splits.json, feedback_matrix.npy (cache)
third_party/JevHarness   JevHarness checkout (commit d767603), installed editable in .venv
```

## Setup

```bash
/opt/homebrew/bin/python3.12 -m venv .venv          # JevHarness needs Python >= 3.11
.venv/bin/pip install -e "third_party/JevHarness[dev]" numpy tqdm matplotlib
.venv/bin/python -m wordle_env.data                  # -> data/splits.json (70/15/15, seed 0)
.venv/bin/python -m pytest -q tests                  # rule unit tests
.venv/bin/python -m tests.smoke_adapter              # adapter end-to-end, code-only harness, no Jev calls
```

Jev and reflection need keys in a local `.env` (never commit it):
`AI_GATEWAY_API_KEY` (Jev via Vercel) or `TYPESAFE_API_KEY` (Jev direct), plus a key for the authoring/reflection LLM.

## Baselines (all 2315 answers)

| Method | mean turns | solved | max |
|---|---|---|---|
| Greedy entropy, opener `salet` (`python -m baselines.entropy_solver [all|train|select|test]`) | 3.433 | 100% | 6 |
| Wordle-master `official_goal_solution` tree | 4.025 | 100% | 5 |
| Wordle-master `official_goal_solution_hard` tree | 3.678 | 100% | 6 |
| Olson (2022) optimum, for reference | 3.421 | 100% | – |

The Wordle-master trees guarantee a win but do not minimise mean turns, so they are not an upper bound.

## Progress 20261127

The engineering setup is done. The code is now a `wordle_env/` package, JevHarness is installed in a Python 3.12 virtual environment, and the data is split 70/15/15 into train / select / test (1620 / 347 / 348 words). All unit tests pass. A code-only harness, with no Jev calls, played 5 complete games through the adapter, so nothing has been spent on API calls yet.

We found two things about rule-based baselines. First, the decision trees bundled with the downloaded Wordle-master repo always win but are not built to minimise average turns: they average 4.02 turns, so they can't serve as an upper bound. Second, our greedy entropy solver averages 3.433 turns with a 100% solve rate when the answer list is known (setting A). That is close to Olson's optimum of 3.421. In setting A every decision can be computed exactly, so Jev has little room to add anything.

So we added setting B, where the harness doesn't know the answer list and only sees the 12,972 legal words. On the test set:

| Solver | Mean turns |
|---|---|
| Entropy solver, uniform prior (every legal word equally likely) | 4.011 |
| Entropy solver, word-frequency prior (from the `wordfreq` library) | 3.649 |
| Entropy solver, answer list known (setting A) | 3.431 |

The frequency prior closes about 62% of the gap. The remaining ~0.22 turns is where common-sense judgment matters. Examples are traps like `_aunt`, where many words differ by one letter, and the fact that Wordle answers are rarely plurals.

The Jev harness now has a clear target in setting B: it must average below 3.649 to show that Jev adds something code alone can't. Possible next steps:
- widen the tuning grid to make the frequency baseline more solid;
- build the LLM-every-turn baseline;
- start the first Jev harness.

Before any real Jev calls, API keys need to go into `.env`.

## LLM-every-turn baseline

This baseline queries a locally hosted Ollama model once for every Wordle
turn. It does not need an API key or incur a per-token provider charge. Install
Ollama, start its local service, and pull a model before evaluating. Check the [Download Ollama website](https://ollama.com/download/windows) for how to download Ollama on your operating system.

```bash
ollama pull qwen2.5:3b
python -m baselines.llm_solver --split test --model qwen2.5:3b
```

The default test evaluation reports average turns (unsolved games count as
seven, matching `wordle_env.game`), success rate, average latency per turn in
seconds, token counts, and direct inference cost. The reported monetary cost
is `$0.00` for local inference; electricity and hardware costs are excluded
rather than estimated without measured power usage. Use `--max-games 2` for a
small connection check before running the full test split. Ollama's local URL
can be overridden with `--host` or `OLLAMA_HOST`.
After each run, the script saves a turns-to-solve histogram to
`figures/llm_baseline_histogram.png`. Solved games are grouped by turns 1–6;
unsolved games are shown separately.

Each response must contain exactly one allowed five-letter word. If the model
returns malformed output or an invalid word, the baseline retries up to three
times with a correction prompt and up to eight similar remaining candidates.
If all retries fail, it uses the closest retrieved candidate (or the first
remaining candidate if there are no suggestions), logs a warning, and
increments `fallback_guesses` in the metrics. The invalid model response
itself is never sent to the game.

The policy validates guesses against `data/allowed.txt`. Separately, it filters
possible answers from `data/answers.txt` against every guess and feedback in
the current game. It omits the candidate list on turn one, when there has been
no feedback to narrow it; on subsequent turns it gives the remaining candidates
to the LLM. The LLM may still choose any legal probe guess; if retries fail,
the fallback is selected from the remaining possible answers. This is a hybrid
LLM-plus-rule-based baseline and assumes the full answer vocabulary is known,
but never reveals the specific hidden answer.
