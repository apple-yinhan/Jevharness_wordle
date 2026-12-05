"""GEPA evolution of a Wordle harness (setting B by default).

Dry runs:
    # free: mock Jev, reflection prompt is only measured (no model call)
    .venv/bin/python -m experiments.run_gepa --mock --proposer inspect --rounds 1 --batch 10 --val 5
    # mock Jev + one real Haiku reflection, to check the proposal is valid
    .venv/bin/python -m experiments.run_gepa --mock --proposer haiku --rounds 1 --batch 10 --val 5

Real run (paid Jev; reflection on the local Claude subscription):
    .venv/bin/python -m experiments.run_gepa --proposer haiku --rounds 5 --batch 10 --val 347 --max-calls 20000

Runs are stored under runs/gepa/ (git-ignored). The selected harness can be
frozen afterwards with auto_jev.evolution.freeze_run.
"""
import argparse
import json
import os
from pathlib import Path

from dotenv import load_dotenv

from auto_jev.evolution import run_evolution
from auto_jev.frozen import build_task_contract
from auto_jev.providers import JevClient, Proposer, ProposerError
from auto_jev.storage import RunStore
from experiments.run_jev import BudgetJev
from wordle_env.adapter import evaluate_episode

ROOT = Path(__file__).resolve().parent.parent
CLAUDE_CLI = os.environ.get("CLAUDE_CLI") or str(
    Path.home() / ".cursor/extensions/anthropic.claude-code-2.1.337-darwin-arm64/resources/native-binary/claude")

TASK_CONTEXT = {
    "objective": "Solve Wordle in as few turns as possible: score = 7 - turns (solved in 1 turn -> 6, "
                 "unsolved after 6 turns or an illegal guess -> 0). Maximise the mean score.",
    "rules": "Each turn the harness outputs one legal five-letter guess. Feedback per letter: G = correct "
             "letter and position, Y = letter is in the word at another position, B = letter absent "
             "(duplicate letters follow the official two-pass rule).",
    "setting": "Setting B: the harness does NOT see the official answer list. obs contains turn, max_turns, "
               "history (guess + feedback), feedback_legend and allowed_guesses (all 12,972 legal words as one "
               "space-separated string). The hidden answers are familiar English words chosen by an editor, "
               "so only some legal words are plausible answers.",
    "costs": "Every Jev request costs money and adds about 150-300 ms of latency. At equal accuracy, prefer "
             "fewer and smaller Jev requests.",
}


class InspectProposer:
    """Records the reflection prompt size and stops; never calls a model."""

    def __init__(self, max_prompt_bytes):
        self.config = {"kind": "inspect", "max_prompt_bytes": max_prompt_bytes,
                       "reflection_encoding": "lossless_dag"}
        self.metadata = dict(self.config)
        self.stats = {"calls": 0}

    def __call__(self, prompt):
        self.stats["calls"] += 1
        size = len(prompt.encode("utf-8"))
        print(f"[inspect] reflection prompt: {size:,} bytes "
              f"({100 * size / self.config['max_prompt_bytes']:.0f}% of the cap); stopping before any model call")
        raise ProposerError(f"inspect mode: prompt of {size} bytes measured, no model called")


class JevForGepa(BudgetJev):
    """BudgetJev plus the attributes run_evolution reads from a Jev client."""

    @property
    def mock(self):
        return getattr(self.inner, "mock", False)

    @property
    def metadata(self):
        return self.inner.metadata

    @property
    def stats(self):
        return self.inner.stats


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--seed-harness", default="harnesses/b_jev_prior_only.json")
    p.add_argument("--setting", choices=("A", "B"), default="B")
    p.add_argument("--rounds", type=int, default=5)
    p.add_argument("--batch", type=int, default=10)
    p.add_argument("--val", type=int, default=347, help="number of select-split games used for validation")
    p.add_argument("--proposer", choices=("inspect", "haiku", "sonnet"), default="inspect")
    p.add_argument("--effort", default="high")
    p.add_argument("--max-prompt-bytes", type=int, default=1_000_000)
    p.add_argument("--max-calls", type=int, default=20000, help="hard cap on real Jev requests")
    p.add_argument("--mock", action="store_true", help="fake Jev answers (free)")
    p.add_argument("--name", default=None)
    p.add_argument("--seed", type=int, default=0)
    a = p.parse_args(argv)

    load_dotenv(ROOT / ".env")
    splits = json.loads((ROOT / "data" / "splits.json").read_text())
    train, validation = splits["train"], splits["select"][:a.val]
    seed = json.loads((ROOT / a.seed_harness).read_text())

    inner = JevClient(mock=True) if a.mock else JevClient(
        transport="typesafe", cache_dir=ROOT / "runs" / "jev_cache", cache_namespace="wordle")
    jev = JevForGepa(inner, a.max_calls)

    if a.proposer == "inspect":
        proposer = InspectProposer(a.max_prompt_bytes)
    else:
        proposer = Proposer({"kind": "claude_cli", "executable": CLAUDE_CLI,
                             "model": {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5"}[a.proposer],
                             "effort": a.effort, "timeout": 1800,
                             "max_prompt_bytes": a.max_prompt_bytes, "reflection_encoding": "lossless_dag"})

    contract = build_task_contract(evaluate_episode, files=[
        str(ROOT / f) for f in ("wordle_env/adapter.py", "wordle_env/game.py", "wordle_env/data.py",
                                "data/answers.txt", "data/allowed.txt", "data/splits.json")])
    store = RunStore(str(ROOT / "runs" / "gepa"))
    name = a.name or f"wordle{a.setting}_{a.proposer}{'_mock' if a.mock else ''}_r{a.rounds}_b{a.batch}_v{a.val}"
    try:
        result = run_evolution(
            train, validation, jev=jev, proposer=proposer, store=store, run_name=name,
            seed_pipeline=seed, evaluator=evaluate_episode, task_id="wordle",
            costs={"setting": a.setting}, task_context=TASK_CONTEXT, task_contract=contract,
            reflection_batch_size=a.batch, evolution_rounds=a.rounds, seed=a.seed)
        print(json.dumps({k: result[k] for k in ("run_id", "best_hash", "best_score", "candidates",
                                                  "rounds_completed", "rounds_accepted", "stop_reason")},
                         indent=1, default=str))
    finally:
        print(json.dumps({"real_jev_calls": jev.real_calls, "short_circuits": jev.short_circuits,
                          "jev_stats": inner.stats, "proposer_stats": getattr(proposer, "stats", {})},
                         indent=1, default=str))


if __name__ == "__main__":
    main()
