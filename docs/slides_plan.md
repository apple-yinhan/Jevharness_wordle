# Presentation plan (about 12 slides)

Audience: the AI Systems course (instructor and classmates), a talk of roughly 12–15 minutes.
Every number below is mean turns on the test split (348 games; lower is better), unless stated otherwise.
Source of the numbers: README.md (sections Baselines, Progress, Conclusions).

---

## Slide 1 — Title

- **Title:** JevHarness for Wordle: an LLM-authored harness with the Jev judgment model
- Team names, course, date
- Optional: a small Wordle board image (draw our own; do not use the NYT design)

## Slide 2 — Motivation and research questions

- **Message:** Can a harness of code plus a cheap judgment model play a game better than asking an LLM every turn? Can it improve itself?
- Research questions (from the proposal):
  1. Does a JevHarness beat an LLM that is asked on every turn?
  2. How close does it get to a rule-based solver?
  3. Does reflection plus GEPA improve the harness over 5 rounds?
  4. What does it cost in latency and money?
- **Visual:** the four questions as a numbered list. Each one returns on the summary slide (slide 12).

## Slide 3 — Wordle as a benchmark

- Rules in one line: 6 guesses, feedback per letter (G / Y / B), score = 7 − turns, unsolved counts as 7.
- Data:
  - 2,315 possible answers;
  - 12,972 legal guesses;
  - split 70 / 15 / 15 into train / select / test (seed 0).
- Two settings:
  - **A**: the answer list is visible to the harness;
  - **B**: only the legal-word list is visible. The harness must judge which words look like real answers.
- Protocol: train is for reflection, select is for choosing a harness, and test is used once per frozen harness.
- **Visual:** a small example game (guess + coloured feedback) and the split bar.

## Slide 4 — What is a JevHarness?

- A harness is a small program (PipelineSpec) made of nodes:
  - **Python nodes:** sandboxed, no imports, 2 s CPU;
  - **Jev nodes:** ask the Jev model *choice* / *noul* (probability 0..1) / *score* questions; at most 255 options.
- Jev is a judgment model: fast (~150–300 ms) and cheap (~$0.04 per million input tokens). It does not generate text.
- The trusted adapter turns each game state into an observation and checks that the guess is legal.
- **Visual:** a diagram: observation → filter (code) → Jev question → rank (code) → guess.

## Slide 5 — Baselines

- **Rule-based:**
  - greedy entropy solver: setting A 3.431, setting B 4.011 (uniform prior);
  - entropy solver + `wordfreq` prior: setting B 3.649.
- **LLM asked every turn:** qwen2.5:7b, 4.247 (setting A).
- Simple references: first consistent candidate 3.793; random consistent candidate 3.902.
- **Visual:** `figures/llm_baseline_histogram.png` and a bar chart of the baselines.
- Speaker note: the entropy solver is a strong reference; it picks the guess that splits the remaining words most evenly.

## Slide 6 — Our harnesses

- **Setting A:**
  - `jev_minimal`: code filters candidates, Jev picks among all of them;
  - `jev_v0`: code filters and ranks the top 5 by features, Jev picks one;
  - `code_only_v0`: same as `jev_v0`, but always takes the top-ranked guess (ablation).
- **Setting B:**
  - `b_jev_v0`: Jev judges "could this word be a Wordle answer?" (noul); code ranks guesses with that prior; Jev picks among the top 5;
  - `b_jev_prior_only`: same without the final Jev choice;
  - `b_code_only`: uniform prior, no Jev.
- **Visual:** a table with one row per harness: what code does and what Jev does.

## Slide 7 — Result 1: harness vs LLM vs solver (setting A)

| Method | Mean turns |
|---|---|
| qwen2.5:7b every turn | 4.247 |
| Jev minimal | 3.810 |
| First candidate | 3.793 |
| Jev v0 | 3.477 |
| Code-only v0 | 3.480 |
| Entropy solver | **3.431** |

- **Message:**
  - The harness beats the LLM-every-turn baseline by 0.77 turns.
  - The gain comes from structure: filtering removes illegal and inconsistent guesses.
  - Jev's final choice adds nothing: code-only matches Jev v0 (3.480 vs 3.477; 8 games better, 7 worse).
- **Visual:** horizontal bar chart.

## Slide 8 — Result 2: where Jev helps (setting B)

| Method | Mean turns |
|---|---|
| `b_code_only` (no Jev) | 4.063 |
| Entropy, uniform prior | 4.011 |
| `b_jev_prior_only` | 3.675 |
| `b_jev_v0` | 3.670 |
| Entropy + `wordfreq` prior | 3.649 |
| Setting A bound (answer list known) | 3.431 |

- **Message:**
  - Jev's prior saves **0.388 turns**, 95% CI [−0.471, −0.310]. That closes about 62% of the gap to knowing the answer list.
  - The final Jev choice again adds nothing (−0.006, not significant).
- **Visual:** bar chart with the gap to the setting A bound shaded.

## Slide 9 — How good is Jev's judgment?

- AUC for separating real answers from other words: Jev 0.968 vs `wordfreq` 0.956. In turns, the two tie (+0.026, not significant).
- Average Jev probability: 0.64 for real answers, 0.19 for other words.
- Errors:
  - top-rated non-answers are common words that are simply not on the list (`poach`, `naked`, `laser`);
  - lowest-rated answers are Greek letters and irregular plurals (`kappa`, `sigma`, `radii`, `cacti`).
- Why the better judgment does not yet give fewer turns: on turn 2, about half the games have more than 255 candidates, and then Jev is not asked.
- **Visual:** two overlapping histograms of the Jev probability (answers vs non-answers) and a short list of examples.

## Slide 10 — GEPA self-improvement

- Setup:
  - seed `b_jev_prior_only`; 5 rounds;
  - Claude Haiku 5.5 reflects on the traces of 10 train games per round;
  - a child is accepted only if it strictly beats its parent on that batch;
  - the best candidate on select is frozen and run once on test.
- Rounds: 5 valid proposals, 2 accepted. Select scores: 3.594 (seed) → 3.608 → **3.579**.
- Test: 3.730 vs seed 3.675, difference +0.055 [0.000, +0.109]. The selected harness is slightly worse, and the median decision time rose from 187 to 345 ms.
- What changed: only the ranking code (expected-turns search, endgame rules). The Jev question was never touched.
- **Message:** the small select gain was noise (selection bias), and reflection did not find a better use of Jev.
- **Visual:** a line of the select score per round, plus the test bars for seed vs GEPA.

## Slide 11 — Cost and latency

- **Jev:**
  - about $0.0001 per game; $0.02–0.04 per full test run;
  - about $0.11 for the whole project, out of a $5 budget;
  - median 190–350 ms per decision that calls Jev.
- **GEPA reflection:** 5 Haiku calls, about 1.9 M input tokens, about 14 min. This ran on the subscription; it would be about $1.9 at API list prices.
- **Rule-based solvers:** about 0 cost, milliseconds per decision.
- qwen2.5:7b: latency and token numbers are still to be logged (pending).
- **Visual:** a table with columns turns / latency / cost per method.

## Slide 12 — Conclusions and limitations

- Answers to the four questions:
  1. **Harness vs LLM:** yes, it clearly beats qwen asked every turn (3.477 vs 4.247).
  2. **Harness vs solver:** close, but not better (3.477 vs 3.431). Exact search belongs in code.
  3. **GEPA:** no improvement in 5 rounds with Haiku (test +0.055).
  4. **Cost and latency:** cheap and fast enough. Jev is worth using where world knowledge is needed (setting B prior: −0.388 turns).
- Limitations:
  - one data split, 348 test games;
  - one GEPA run, with a small reflection model;
  - the qwen latency data is pending.
- Future work:
  - ask Jev when more than 255 candidates remain;
  - a stronger reflection model or more rounds;
  - other games where judgment matters more than search.
