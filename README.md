# JevHarness for Wordle

## Layout

```
wordle_env/        game rules, word lists + splits, trusted JevHarness adapter
baselines/         baselines that do not use Jev
  entropy_solver.py     greedy max-entropy solver (setting A: answers known; B: only legal words)
  freq_prior_solver.py  setting B entropy solver with a word-frequency prior
  llm_solver.py         local Ollama model queried on every turn
  optimal_tree.py       replays a Wordle-master decision tree (NOT mean-optimal, see below)
harnesses/         JevHarness PipelineSpec harnesses; src/ holds the Python source of their code nodes
  jev_v0.json           [A] code filters + ranks top-5 guesses with features, Jev picks one
  code_only_v0.json     [A] ablation: same code, always takes the top-ranked guess (no Jev)
  jev_minimal.json      [A] code only filters candidates, Jev picks among all of them
  b_jev_v0.json         [B] Jev judges which candidates look like Wordle answers (prior),
                            code ranks guesses with that prior, Jev picks among the top 5
  b_jev_prior_only.json [B] ablation: Jev prior + code ranking, take top-1
  b_code_only.json      [B] ablation: uniform prior + code ranking, take top-1 (no Jev)
  b_gepa_best.json      [B] harness selected by GEPA (candidate 4fa86266), frozen
experiments/       run_jev.py (budget-guarded Jev runs), run_code_only.py, compact.py,
                   run_gepa.py (GEPA evolution with JevHarness run_evolution)
results/           compact per-game / per-decision results (committed)
runs/              Jev response cache and full raw traces (git-ignored, can be 100s of MB)
tests/             pytest unit tests + adapter smoke test
data/              answers.txt (2315), allowed.txt (12972), splits.json, feedback_matrix*.npy (cache)
third_party/JevHarness   JevHarness submodule (commit d767603), installed editable in .venv
docs/              project proposal, slides_plan.md (presentation outline)
```

## Setup

```bash
/opt/homebrew/bin/python3.12 -m venv .venv          # JevHarness needs Python >= 3.11
.venv/bin/pip install -e "third_party/JevHarness[dev]" numpy tqdm matplotlib wordfreq
.venv/bin/python -m wordle_env.data                  # -> data/splits.json (70/15/15, seed 0)
.venv/bin/python -m pytest -q tests                  # rule unit tests
.venv/bin/python -m tests.smoke_adapter              # adapter end-to-end, code-only harness, no Jev calls
```

Jev needs a key in a local `.env` (git-ignored, never commit it): `TYPESAFE_API_KEY=...`
(or `AI_GATEWAY_API_KEY` for Jev via Vercel). We use the TypeSafe direct transport.

Running harnesses:

```bash
# free: fake Jev answers, checks the harness runs
.venv/bin/python -m experiments.run_jev --harness harnesses/jev_v0.json --split train --games 10 --max-calls 100 --mock
# paid: real Jev, hard cap on the number of requests
.venv/bin/python -m experiments.run_jev --harness harnesses/jev_v0.json --split test --games 348 --max-calls 1500
# code-only ablation, no Jev
.venv/bin/python -m experiments.run_code_only --harness harnesses/code_only_v0.json --split test
# setting B (the harness does not see the answer list): add --setting B
.venv/bin/python -m experiments.run_code_only --harness harnesses/b_code_only.json --setting B --split test
```

`run_jev.py` protects the budget: a question with a single option is answered locally
(turn 1 opener, <= 2 candidates left), `--max-calls` caps real requests, and responses
are cached in `runs/jev_cache`, so an identical request is never paid twice.

GEPA evolution (reflection by the local Claude CLI, Haiku 5.5; set `CLAUDE_CLI` if `claude` is not in the default location):

```bash
# free dry run: fake Jev, only measures the reflection prompt size
.venv/bin/python -m experiments.run_gepa --mock --proposer inspect --rounds 1 --batch 10 --val 5
# real run used in Progress 20261205
.venv/bin/python -m experiments.run_gepa --proposer haiku --rounds 5 --batch 10 --val 347 --max-calls 20000
```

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
ollama pull qwen2.5:7b
python -m baselines.llm_solver --split test --model qwen2.5:7b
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

## Progress 20261203

**LLM baseline (from Sebastian).** A local `qwen2.5:7b` (Ollama) is asked for a guess on every turn. From turn 2 on, the prompt contains the history and the full list of remaining possible answers, computed by code from `answers.txt`; the model may still type any legal word. This is setting A (answer list known). On the test split it averages **4.247** turns and solves 97.4% of games, which is worse than simply guessing a random remaining candidate (3.902). Latency and token counts were not saved for this run.

**First Jev harnesses.** Jev cannot write free text: it only picks from a list of options (at most 255), scores, or estimates a probability. We built two harnesses, both opening with `salet`:

- `jev_minimal`: code only filters the remaining candidates and Jev picks one of them. The options carry no extra information. This gives Jev the same information as the LLM baseline.
- `jev_v0`: code filters the candidates, adds 40 "probe" words (legal words that cannot be the answer but split the candidates well), computes for every option how many feedback groups it creates and how many answers are expected to remain, and gives Jev the top 5 with these numbers.
- `code_only_v0`: the same code as `jev_v0`, but it always takes the code's top-ranked guess. This ablation isolates what Jev adds.

**Results, setting A, test split (348 games):**

| Method | What code does | Mean turns | Solved | Cost per game | Latency |
|---|---|---|---|---|---|
| Entropy solver (upper bound) | everything | 3.431 | 100% | 0 | ~1 ms |
| **Jev v0** | filter + features + top-5, Jev picks | **3.477** | 100% | ~$0.00002 | Jev call 177 ms median |
| Code-only v0 | filter + features, take top-1 | 3.480 | 100% | 0 | ~120 ms (sandbox) |
| Jev minimal | filter only, Jev picks | 3.810 | 98.9% | ~$0.00002 | Jev call 177 ms median |
| First candidate (`salet`) | filter only | 3.793 | 98.9% | 0 | – |
| Random candidate (`salet`, 20 seeds) | filter only | 3.902 | ~98.3% | 0 | – |
| qwen2.5:7b every turn | filter only, LLM picks | 4.247 | 97.4% | local | not recorded |

Jev pricing is about $0.042 per million input tokens (output free, third-party figure). Both test runs together cost about $0.013.

**What this shows:**

1. **The code features do most of the work.** Going from "filter only" (3.810) to "filter + features" (3.480) saves 0.33 turns per game. With features, the harness is within 0.05 turns of the entropy solver.
2. **Jev adds no measurable gain in setting A.** Jev v0 chose the code's top option in 85% of its decisions. Against code-only, it was better in 8 games, worse in 7, and the same in 333, a total difference of 1 turn over 348 games. When Jev deviated, it was usually choosing between options with identical numbers, and it tended to prefer the more common word (`rapid` over `rabid`).
3. **Without features, Jev barely beats random.** On turn 2, with 221 indistinguishable options, Jev's probabilities are almost uniform (confidence 0.03). It cannot simulate Wordle feedback in its head. All 4 failures are one-letter traps (`baste`: taste, paste, caste, haste, waste), which need a probe word that the minimal harness never offers.
4. **Jev beats the LLM baseline, but mostly by construction.** Jev can only pick real candidates, so it never makes the poor guesses the 7B model makes, and it was given a strong fixed opener.

**Next steps.** Setting A is close to saturated (the gap to the upper bound is 0.046 turns), so GEPA evolution there has little room. We plan to run the Jev and GEPA experiments in **setting B** (only the legal word list is known). There the code-only entropy solver falls to 4.011 (3.649 with a word-frequency prior), and judging which candidate looks like a real Wordle answer is exactly the kind of decision Jev is built for. This needs: a setting-B adapter, a setting-B v0 harness, then code-only vs. Jev, then GEPA.

## Progress 20261203 (2): setting B harness

**Setting B in the adapter.** `evaluate_episode(..., setting="B")` (and `--setting B` in the runners) removes `answer_pool` from the observation, so the harness only knows the 12,972 legal words. Setting A stays the default.

**Harness design (`b_jev_v0`).** Code computes, Jev judges:

1. `filter` (Python): keeps every legal word that fits all feedback so far.
2. `prior` (Jev, one request): for each remaining word, a `noul` question "could this be the answer of a daily Wordle puzzle?". One request holds up to 255 questions. With more than 255 words (often on turn 2) or only one word, no request is sent and the prior is uniform.
3. `rank` (Python): uses Jev's probabilities as weights. For the 150 most likely words plus 40 probe words, it computes the chance of winning now, the expected turns still needed, the number of feedback groups and the worst case. It keeps the top 5.
4. `ask` (Jev, choice): picks one of the 5, each described with those numbers.

Opener is `tares` (the best uniform-prior opener). Each decision with Jev makes two sequential calls, about 450–560 ms in total.

**Results so far.**

| Method (setting B, test split) | Mean turns | Solved | Status |
|---|---|---|---|
| Entropy solver, uniform prior (no Jev) | 4.011 | 100% | done |
| `b_code_only`: our harness code, uniform prior (no Jev) | **4.063** | 100% | done (select 3.905, train 3.983) |
| Entropy solver + `wordfreq` prior (no Jev) | 3.649 | 99.7% | done |
| `b_jev_prior_only`: Jev prior + code top-1 | **3.675** | 100% | done (20261204) |
| `b_jev_v0`: Jev prior + Jev choice | **3.670** | 99.7% | done (20261204) |
| Entropy solver, answer list known (setting A, reference) | 3.431 | 100% | done |

**One paid pilot game (`privy`, train).** `b_jev_v0` solved it in 4 turns; `b_code_only` needed 5. On turn 4, three words fit (`privy`, `gripy`, `prill`). The uniform code guessed the obscure `gripy` first; the Jev prior gave `privy` 46%, `gripy` 33%, `prill` 21%, and Jev chose `privy`. The prior is useful but not sharp: an obscure word still got 33%. The game used 5 paid calls and 5,113 input tokens (about $0.0002). A prior request with 255 questions can reach about 20k tokens.

## Progress 20261204: setting B results with Jev

Both Jev harnesses were run once on the full test split (348 games each, no errors). Results files: `results/b_jev_prior_only_test.json`, `results/b_jev_v0_test.json`.

| Method (setting B, test) | What Jev does | Mean turns | Solved | Turns 2 / 3 / 4 / 5 / 6 / failed |
|---|---|---|---|---|
| `b_code_only` (no Jev) | nothing | 4.063 | 100% | – |
| Entropy solver, uniform prior (no Jev) | nothing | 4.011 | 100% | – |
| **`b_jev_prior_only`** | judges which words look like Wordle answers; code takes top-1 | **3.675** | **100%** | 6 / 130 / 185 / 25 / 2 / 0 |
| **`b_jev_v0`** | same judgment, then Jev also picks among the top 5 | **3.670** | 99.7% | 7 / 133 / 179 / 27 / 1 / 1 |
| Entropy solver + `wordfreq` prior (no Jev) | nothing | 3.649 | 99.7% | – |
| Answer list known (setting A, reference) | – | 3.431 | 100% | – |

**Paired, per-game comparisons** (95% bootstrap confidence intervals, 10,000 resamples):

| Comparison | Mean difference (turns) | 95% CI | Games better / worse | Verdict |
|---|---|---|---|---|
| Jev prior vs no Jev (`b_jev_prior_only` − `b_code_only`) | **−0.388** | [−0.471, −0.310] | 135 / 25 | clearly better |
| Adding the final Jev choice (`b_jev_v0` − `b_jev_prior_only`) | −0.006 | [−0.043, +0.032] | 22 / 21 | no difference |
| Jev prior vs `wordfreq` prior | +0.026 | [−0.049, +0.098] | 57 / 72 | no significant difference |

**Findings.**

1. **Jev's judgment clearly helps.** Asking Jev "could this word be a Wordle answer?" saves 0.39 turns per game. This is the first clear, significant gain that comes from Jev. It closes about 62% of the gap between not knowing and knowing the answer list (4.063 → 3.675, with 3.431 as the bound).
2. **The final Jev choice still adds nothing**, as in setting A. Jev's value is in judging, not in picking among options the code has already scored.
3. **Jev ties with `wordfreq` in turns, but its judgment is more accurate.** On the 6,000 distinct words Jev judged during the test run, its ability to separate real answers from other words is AUC 0.968, against 0.956 for `wordfreq` on the same words. Real answers get 0.64 on average, other words 0.19. Two likely reasons the better judgment does not yet give fewer turns:
   - On turn 2, about half the games have more than 255 candidate words, and then Jev is not asked at all (uniform prior).
   - Our harness's ranking code is slightly weaker than the entropy solver (4.063 vs 4.011 with a uniform prior).
4. **Where Jev's judgment goes wrong.** Non-answers it rated highest are common words that simply are not in the original 2,315-word list (`poach`, `naked`, `misty`, `shred`, `laser`), so these are reasonable judgments. Real answers it rated lowest are Greek letters (`kappa`, `sigma`, `theta`), irregular plurals (`radii`, `cacti`), and words like `quasi` and `ralph`. The prior question's wording ("almost never plurals, proper nouns, obscure words") likely pushes these down.

**Cost and latency.** The two runs used about 1.03 M input tokens, about **$0.043**. Total Jev spend so far is about **$0.06** of the $5 budget. A decision that calls Jev takes about 350 ms (median; p95 0.4–0.6 s), because the prior request is followed by the choice request in `b_jev_v0`.

**Tooling fix.** `experiments/compact.py` now keeps the `noul` probability of each judgment; the two result files above were regenerated from the raw traces.

## Progress 20261205: GEPA evolution in setting B

**Setup.** `experiments/run_gepa.py` calls JevHarness `run_evolution` (GEPA).
- **Seed:** `b_jev_prior_only`. The final Jev choice in `b_jev_v0` added nothing, so it was left out.
- **Rounds:** 5. Each round, Claude Haiku 5.5 (local Claude CLI, `effort=high`) reads the full traces of 10 train games and proposes one new harness.
- **Acceptance:** a proposal is accepted only if it strictly beats its parent on the same 10 games. An accepted candidate is then scored on the full select split (347 games).
- **Task description:** Haiku got only a neutral one (rules, setting B, score, costs). We did not give it our own analysis of weaknesses.
- **Final choice:** the best mean on select. That harness was frozen as `harnesses/b_gepa_best.json` and run once on test.

**Rounds** (select, 347 games, mean turns; lower is better):

| Round | Candidate | Change proposed by Haiku | Result | Select |
|---|---|---|---|---|
| 0 | `f9df13f0` (seed) | – | – | 3.594 |
| 1 | `e80d6230` | weight the Jev prior by letter-bigram familiarity | rejected on train batch | – |
| 2 | `3a588e70` | extra heuristic node as fallback prior, endgame rules | rejected on train batch | – |
| 3 | `490e102a` | rank guesses by estimated expected turns, endgame rules | accepted | 3.608 |
| 4 | `53aafc39` | exact expected-turns ranking | rejected on train batch | – |
| 5 | `4fa86266` (child of round 3) | exact expected turns for groups of at most 8 words, log3 estimate for larger groups, larger guess pool | accepted, **best** | **3.579** |

All five proposals were valid harnesses.

**What GEPA changed, and what it left alone.**
- Every accepted change is in the code ranking node:
  - expected-turns search;
  - endgame rules:
    - with one guess left, maximise the chance of winning now;
    - with two guesses left, maximise the chance of winning within two guesses.
- The Jev question, its wording and the 255-candidate limit were never changed. So GEPA did not find a better way to use Jev.

**Test result** (348 games, run once, `results/b_gepa_best_test.json`):

| Harness (setting B, test) | Mean turns | Solved | Turns 2 / 3 / 4 / 5 / 6 | Decision latency, median (p95) |
|---|---|---|---|---|
| `b_jev_prior_only` (seed) | **3.675** | 100% | 6 / 130 / 185 / 25 / 2 | 187 ms (410 ms) |
| `b_gepa_best` | 3.730 | 100% | 6 / 116 / 195 / 28 / 3 | 345 ms (553 ms) |

Paired comparison, GEPA best minus seed (95% bootstrap CI, 10,000 resamples):

| Split | Difference (turns) | 95% CI | Games better / worse |
|---|---|---|---|
| Select | −0.014 | [−0.066, +0.037] | – |
| Test | +0.055 | [0.000, +0.109] | 33 / 52 |

**Findings.**
1. **GEPA did not improve the harness.**
   - The small gain on select (−0.014) was not significant.
   - On test, the selected harness is 0.055 turns *worse* than the seed. This is at the edge of significance: only 2.5% of bootstrap resamples are ≤ 0.
   - Picking the best of several candidates on select favoured noise. This is selection bias with a small effect size.
2. **The reflection model rewrote the solver, not the use of Jev.** All accepted changes are search heuristics in Python. The gain from Jev (−0.388 turns vs no Jev, Progress 20261204) comes entirely from the prior that the seed already had.
3. **The evolved harness is slower.** Its exact expected-turns search raises the median decision time from 187 ms to 345 ms.

**Cost.**
- **Jev, GEPA run:** 536 network requests, 1,339 cache hits, about 0.57 M input tokens, about **$0.024**.
- **Jev, test run:** about $0.02.
- **Haiku 5.5:** 5 reflection calls, about 1.9 M input and 0.2 M output tokens, about 14 minutes. This ran on the Claude subscription; it would be about $1.9 at API list prices.
- **Total Jev spend so far:** about **$0.11** of the $5 budget.

## Conclusions (relative to the proposal)

All numbers are mean turns on the test split (348 games); lower is better.

1. **JevHarness clearly beats asking an LLM every turn.**
   - Setting A results:

     | Method | Mean turns |
     |---|---|
     | qwen2.5:7b, asked every turn | 4.247 |
     | Jev minimal: code filters, Jev picks among all candidates | 3.810 |
     | Jev v0: code filters and ranks, Jev picks among the top 5 | 3.477 |

   - Jev minimal is about as good as taking the first candidate (3.793). So the gain comes from the harness structure: the code removes guesses that contradict the feedback, so rule mistakes are no longer possible. Letting Jev choose adds little on its own.
2. **JevHarness does not beat the rule-based solver.**
   - Setting A: Jev v0 3.477 vs entropy solver 3.431.
   - The code-only ablation gives the same result as Jev v0 (3.480 vs 3.477).
   - Letting Jev make the final choice among code-ranked guesses adds nothing in either setting. In setting B, `b_jev_v0` minus `b_jev_prior_only` is −0.006 [−0.043, +0.032]. Exact search is best left to code.
3. **Jev helps where the task needs world knowledge.**
   - In setting B the harness does not see the answer list, so it must judge which words look like Wordle answers.
   - Jev's judgment saves 0.388 turns per game over the code-only harness, 95% CI [−0.471, −0.310]. This closes about 62% of the gap to knowing the answer list.
   - Jev separates answers from other words slightly better than `wordfreq` (AUC 0.968 vs 0.956), but ties with the `wordfreq` prior in turns.
   - The division of labour that works: code does what can be computed, Jev does the language judgment.
4. **GEPA self-improvement did not help in our setup.**
   - Settings: 5 rounds, Haiku 5.5 reflection, 10-game batches.
   - The selected harness was −0.014 on select (not significant) and +0.055 on test (worse, at the edge of significance). It was also slower.
   - The reflection model only rewrote search code and never changed how Jev is used.
   - Likely causes: a small reflection model, few rounds, noisy 10-game batches, and selection bias when picking the best candidate on select. This also shows why the test split must stay untouched until the end.
5. **Jev is cheap, and its latency is acceptable.**
   - Cost: about $0.0001 per game, $0.02–0.04 for a full 348-game test run. Total Jev spend for the project is about $0.11.
   - A decision that calls Jev takes a median of about 190–350 ms.
   - The rule-based solvers cost nothing and are almost instant.

**Limitations.**
- One data split (seed 0) and 348 test games.
- A single GEPA run: 5 rounds, with Haiku as the reflection model.
- The qwen baseline has no latency or token logging yet, so the latency and cost comparison with it is still incomplete.

## Next steps

All costs are estimates at about $0.042 per million input tokens.

1. ~~Run both setting-B Jev variants on test.~~ Done (20261204).
2. **Evaluation protocol.** Test results are now fixed for the initial harnesses. From here on, harness changes are judged only on train and select. Test is used once more, for the final harness selected by GEPA.
3. ~~**GEPA evolution in setting B**~~ Done (20261205); see Progress 20261205 for what was actually run (seed `b_jev_prior_only`, Haiku 5.5 reflection, neutral task description). Original plan: Start from `b_jev_v0`, 5 rounds, train for reflection, select (347 games, or a subset) for choosing the final harness. Rough Jev cost: $0.5–1.5. Concrete weaknesses to point the reflection at:
   - turns with more than 255 candidates get no Jev judgment (for example, ask about the 255 most informative or most common-looking words, or split into two requests);
   - the wording of the prior question penalises valid answers such as Greek letters and irregular plurals;
   - the ranking code is 0.05 turns weaker than the entropy solver; the probe-word heuristic ignores letter positions;
   - the final Jev choice adds nothing and doubles the calls; a candidate harness without it is cheaper at the same accuracy.

   Open decision: which LLM does the reflection. The plan is the local Claude CLI (`configs/claude_local.json` in JevHarness), so reflection does not use the Jev budget.
4. ~~**Freeze the selected harness and run it once on test.**~~ Done (20261205): 3.730 turns, not better than the seed (3.675). Test is now used up for GEPA harnesses.
5. **Missing baseline data.** Rerun qwen2.5:7b on test with per-game logging (latency, tokens), locally and for free, so the latency and cost comparison from the proposal can be completed.
6. **Write-up.** Tables for settings A and B, the ablations (code-only, minimal Jev, prior-only), GEPA progress per round, the prior-quality analysis (AUC vs `wordfreq`), and failure cases.
