"""LLM-every-turn Wordle baseline using a locally hosted Ollama model."""
import argparse
from difflib import get_close_matches
import json
import os
import re
from pathlib import Path
from statistics import mean
from urllib.request import Request, urlopen

import matplotlib.pyplot as plt
from tqdm import tqdm

from wordle_env.data import load_words
from wordle_env.game import play_episode, score_guess

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL = "qwen2.5:7b"
WORD_VOCABULARY = ROOT / "data" / "allowed.txt"
ANSWER_VOCABULARY = ROOT / "data" / "answers.txt"
HISTOGRAM_PATH = ROOT / "figures" / "llm_baseline_histogram.png"
_GUESS_RESPONSE = re.compile(
    r"\s*(?:(?:guess|word)\s*(?:is|:|=)\s*)?([a-z]{5})[.!]?\s*",
    re.IGNORECASE,
)
MAX_ATTEMPTS = 3


def load_word_vocabulary(path=WORD_VOCABULARY):
    """Load legal five-letter guesses."""
    words = Path(path).read_text(encoding="utf-8").split()
    invalid = [word for word in words if not re.fullmatch(r"[a-z]{5}", word)]
    if not words or invalid or len(words) != len(set(words)):
        raise ValueError(f"{path} must contain unique lowercase five-letter words")
    return tuple(words)


def filter_candidates(answer_words, history):
    """Return possible answers consistent with every observed guess and feedback."""
    return tuple(
        answer for answer in answer_words
        if all(
            score_guess(turn["guess"], answer) == turn["feedback"]
            for turn in history
        )
    )


class OllamaWordlePolicy:
    """Request one guess from a local Ollama model on every game turn."""

    def __init__(self, model=DEFAULT_MODEL, host=None, timeout=300,
                 valid_words=None, answer_words=None,
                 max_attempts=MAX_ATTEMPTS):
        self.model = model
        self.host = (host or os.environ.get(
            "OLLAMA_HOST", "http://localhost:11434")).rstrip("/")
        self.timeout = timeout
        if max_attempts < 1:
            raise ValueError("max_attempts must be positive")
        self.max_attempts = max_attempts
        legal_words = load_word_vocabulary() if valid_words is None else tuple(
            sorted(set(valid_words))
        )
        if answer_words is None:
            possible_answers = (
                load_word_vocabulary(ANSWER_VOCABULARY)
                if valid_words is None else legal_words
            )
        else:
            possible_answers = tuple(sorted(set(answer_words)))
        invalid_legal = [
            word for word in legal_words
            if not re.fullmatch(r"[a-z]{5}", word)
        ]
        invalid_answers = [
            word for word in possible_answers
            if not re.fullmatch(r"[a-z]{5}", word)
        ]
        if not legal_words or invalid_legal:
            raise ValueError("valid_words must contain five-letter lowercase words")
        if not possible_answers or invalid_answers:
            raise ValueError("answer_words must contain five-letter lowercase words")
        if not set(possible_answers).issubset(legal_words):
            raise ValueError("every possible answer must also be a legal guess")
        self.valid_words = legal_words
        self.allowed = frozenset(legal_words)
        self.answer_words = possible_answers
        self.call_usage = []
        self.fallback_guesses = []

    def _prompt(self, obs, candidates, correction=None, suggestions=()):
        history = obs["history"]
        if history:
            previous = "\n".join(
                f'{turn["guess"]}: {turn["feedback"]}' for turn in history
            )
        else:
            previous = "(none)"
        prompt = (
            "Choose a legal five-letter Wordle guess. Use the feedback history "
            "to narrow down the hidden answer. G means correct letter and "
            "position, Y means the letter is present in another position, and "
            "B means the letter is absent (or no copies remain). Respond with "
            "exactly one lowercase five-letter word and no explanation. You may "
            "choose any legal probe guess, including words outside the candidate "
            "answer list.\n"
            f'Turn {obs["turn"]} of {obs["max_turns"]}.\n'
            f"Previous guesses and feedback:\n{previous}"
        )
        if history:
            prompt += (
                "\nPossible answers consistent with all feedback so far:\n"
                f"{', '.join(candidates)}"
            )
        if correction:
            prompt = (
                f"{prompt}\nYour previous response was invalid: {correction}. "
                "Try again. Reply with exactly one legal five-letter word."
            )
            if suggestions:
                prompt += (
                    "\nChoose exactly one from these valid five-letter words: "
                    f"{', '.join(suggestions)}"
                )
        return prompt

    def __call__(self, obs):
        candidates = filter_candidates(self.answer_words, obs["history"])
        if not candidates:
            raise ValueError(
                "No possible answers remain consistent with the game history"
            )
        correction = None
        suggestions = ()
        last_content = ""
        for _ in range(self.max_attempts):
            payload = {
                "model": self.model,
                "messages": [{
                    "role": "user",
                    "content": self._prompt(
                        obs, candidates, correction, suggestions
                    ),
                }],
                "stream": False,
                "options": {"temperature": 0},
            }
            request = Request(
                self.host + "/api/chat",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=self.timeout) as response:
                result = json.loads(response.read().decode("utf-8"))

            if not isinstance(result, dict):
                raise ValueError("Ollama response must be a JSON object")
            message = result.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, str) or not content.strip():
                raise ValueError("Ollama response did not contain message.content")
            prompt_tokens = result.get("prompt_eval_count")
            completion_tokens = result.get("eval_count")
            if (not isinstance(prompt_tokens, int) or prompt_tokens < 0
                    or not isinstance(completion_tokens, int)
                    or completion_tokens < 0):
                raise ValueError(
                    "Ollama response did not contain valid token counts"
                )

            self.call_usage.append({
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
            })
            last_content = content[:200]
            match = _GUESS_RESPONSE.fullmatch(content)
            if not match:
                correction = "it must contain exactly one five-letter word"
                hint = content.strip().lower()
                suggestions = (
                    get_close_matches(
                        hint, candidates, n=8, cutoff=0.5
                    )
                    if re.fullmatch(r"[a-z]{3,10}", hint) else []
                )
                continue

            guess = match.group(1).lower()
            if guess not in self.allowed:
                correction = f"{guess!r} is not an allowed Wordle guess"
                suggestions = get_close_matches(
                    guess, candidates, n=8, cutoff=0.5
                )
                continue
            return guess

        fallback = suggestions[0] if suggestions else candidates[0]
        self.fallback_guesses.append({
            "response": last_content,
            "guess": fallback,
        })
        tqdm.write(
            f"Warning: Ollama returned no allowed guess after "
            f"{self.max_attempts} attempts (last response: {last_content!r}); "
            f"using legal fallback {fallback!r}."
        )
        return fallback


def summarize(results, call_usage, fallback_guesses=0):
    decisions = [duration for result in results for duration in result["decision_ms"]]
    return {
        "games": len(results),
        "solved": sum(result["solved"] for result in results),
        "success_rate_pct": 100 * mean(result["solved"] for result in results),
        "average_turns": mean(result["turns"] for result in results),
        "average_latency_seconds_per_turn": mean(decisions) / 1000,
        "llm_calls": len(call_usage),
        "fallback_guesses": fallback_guesses,
        "prompt_tokens": sum(call["prompt_tokens"] for call in call_usage),
        "completion_tokens": sum(call["completion_tokens"] for call in call_usage),
        "monetary_cost_usd": 0.0,
        "cost_basis": (
            "Local Ollama inference has no per-token provider charge; "
            "electricity and hardware costs are not included."
        ),
    }


def save_turns_histogram(results, output_path=HISTOGRAM_PATH, split="test",
                         model=DEFAULT_MODEL):
    """Save solved-turn frequencies and an unsolved-game count as a PNG."""
    counts = [
        sum(result["solved"] and result["turns"] == turns for result in results)
        for turns in range(1, 7)
    ]
    counts.append(sum(not result["solved"] for result in results))
    labels = [str(turns) for turns in range(1, 7)] + ["Unsolved"]

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots()
    bars = ax.bar(labels, counts)
    ax.bar_label(bars, padding=3)
    ax.set(
        title=f"Wordle games by turns to solve ({model}, {split} split)",
        xlabel="Turns to solve",
        ylabel="Number of games",
    )
    ax.set_ylim(0, max(counts, default=0) * 1.15 + 1)
    fig.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)
    return output_path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("train", "select", "test", "all"),
                        default="test")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--host", default=None,
                        help="Ollama URL (default: OLLAMA_HOST or localhost)")
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--max-games", type=int, default=None,
                        help="Optional limit for a small smoke evaluation")
    args = parser.parse_args(argv)
    if args.max_games is not None and args.max_games < 1:
        parser.error("--max-games must be positive")

    split_data = json.loads((ROOT / "data" / "splits.json").read_text())
    episodes = split_data[args.split]
    if args.max_games is not None:
        episodes = episodes[:args.max_games]
    _, allowed = load_words()
    policy = OllamaWordlePolicy(
        args.model, args.host, args.timeout
    )
    results = [
        play_episode(policy, episode["answer"], allowed)
        for episode in tqdm(episodes, desc=f"Evaluating {args.split}", unit="game")
    ]
    histogram_path = save_turns_histogram(
        results, split=args.split, model=args.model
    )
    print(json.dumps({
        "split": args.split,
        "model": args.model,
        "host": policy.host,
        "histogram_file": str(histogram_path),
        "metrics": summarize(
            results, policy.call_usage, len(policy.fallback_guesses)
        ),
    }, indent=2))


if __name__ == "__main__":
    main()
