"""Focused tests for the local LLM baseline and its reported metrics."""
import io
import json
from unittest.mock import patch

from baselines.llm_solver import OllamaWordlePolicy, summarize


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_policy_calls_ollama_and_parses_labeled_guess():
    response = FakeResponse(json.dumps({
        "message": {"content": "Guess: CRANE"},
        "prompt_eval_count": 40,
        "eval_count": 2,
    }).encode())
    obs = {"turn": 2, "max_turns": 6,
           "history": [{"guess": "salet", "feedback": "BYBBG"}]}
    with patch("baselines.llm_solver.urlopen", return_value=response) as call:
        policy = OllamaWordlePolicy(model="test-model")
        assert policy(obs) == "crane"

    request = call.call_args.args[0]
    payload = json.loads(request.data)
    assert request.full_url == "http://localhost:11434/api/chat"
    assert payload["model"] == "test-model"
    assert "salet: BYBBG" in payload["messages"][0]["content"]
    assert policy.call_usage == [{"prompt_tokens": 40, "completion_tokens": 2}]


def test_summarize_counts_failed_games_as_seven_turns():
    results = [
        {"solved": True, "turns": 3, "decision_ms": [10, 20, 30]},
        {"solved": False, "turns": 7, "decision_ms": [40]},
    ]
    metrics = summarize(results, [
        {"prompt_tokens": 10, "completion_tokens": 2},
        {"prompt_tokens": 20, "completion_tokens": 3},
        {"prompt_tokens": 30, "completion_tokens": 4},
        {"prompt_tokens": 40, "completion_tokens": 5},
    ])
    assert metrics["average_turns"] == 5
    assert metrics["success_rate_pct"] == 50
    assert metrics["average_latency_ms_per_turn"] == 25
    assert metrics["llm_calls"] == 4
    assert metrics["prompt_tokens"] == 100
    assert metrics["completion_tokens"] == 14
    assert metrics["monetary_cost_usd"] == 0

