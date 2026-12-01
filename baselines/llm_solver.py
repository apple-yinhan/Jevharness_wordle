"""LLM-every-turn Wordle baseline using a locally hosted Ollama model."""
import argparse
import json
import os
import re
from pathlib import Path
from statistics import mean
from urllib.request import Request, urlopen

from wordle_env.data import load_words
from wordle_env.game import play_episode

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL = "qwen2.5:3b"
_WORD = re.compile(r"\b[a-z]{5}\b", re.IGNORECASE)
_LABELED_GUESS = re.compile(
    r"\b(?:guess|word)\s*(?:is|:|=)\s*([a-z]{5})\b", re.IGNORECASE
)


class OllamaWordlePolicy:
    """Request one guess from a local Ollama model on every game turn."""

    def __init__(self, model=DEFAULT_MODEL, host=None, timeout=300):
        self.model = model
        self.host = (host or os.environ.get(
            "OLLAMA_HOST", "http://localhost:11434")).rstrip("/")
        self.timeout = timeout
        self.call_usage = []

    def _prompt(self, obs):
        history = obs["history"]
        if history:
            previous = "\n".join(
                f'{turn["guess"]}: {turn["feedback"]}' for turn in history
            )
        else:
            previous = "(none)"
        return (
            "Choose a legal five-letter Wordle guess. Use the feedback history "
            "to narrow down the hidden answer. G means correct letter and "
            "position, Y means the letter is present in another position, and "
            "B means the letter is absent (or no copies remain). Respond with "
            "exactly one lowercase five-letter word and no explanation.\n"
            f'Turn {obs["turn"]} of {obs["max_turns"]}.\n'
            f"Previous guesses and feedback:\n{previous}"
        )

    def __call__(self, obs):
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": self._prompt(obs)}],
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
                or not isinstance(completion_tokens, int) or completion_tokens < 0):
            raise ValueError("Ollama response did not contain valid token counts")

        labeled = _LABELED_GUESS.search(content)
        if labeled:
            guess = labeled.group(1)
        else:
            cleaned = re.sub(
                r"^\s*(?:guess|word)\s*[:=-]\s*", "", content, flags=re.IGNORECASE
            )
            match = _WORD.search(cleaned)
            if not match:
                raise ValueError(
                    f"Ollama returned no five-letter guess: {content[:200]!r}"
                )
            guess = match.group(0)

        self.call_usage.append({
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
        })
        return guess.lower()


def summarize(results, call_usage):
    decisions = [duration for result in results for duration in result["decision_ms"]]
    return {
        "games": len(results),
        "solved": sum(result["solved"] for result in results),
        "success_rate_pct": 100 * mean(result["solved"] for result in results),
        "average_turns": mean(result["turns"] for result in results),
        "average_latency_ms_per_turn": mean(decisions),
        "llm_calls": len(call_usage),
        "prompt_tokens": sum(call["prompt_tokens"] for call in call_usage),
        "completion_tokens": sum(call["completion_tokens"] for call in call_usage),
        "monetary_cost_usd": 0.0,
        "cost_basis": (
            "Local Ollama inference has no per-token provider charge; "
            "electricity and hardware costs are not included."
        ),
    }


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
    policy = OllamaWordlePolicy(args.model, args.host, args.timeout)
    results = [play_episode(policy, episode["answer"], allowed)
               for episode in episodes]
    print(json.dumps({
        "split": args.split,
        "model": args.model,
        "host": policy.host,
        "metrics": summarize(results, policy.call_usage),
    }, indent=2))


if __name__ == "__main__":
    main()
