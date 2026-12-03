"""Focused tests for the local LLM baseline and its reported metrics."""
import io
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from baselines.llm_solver import (
    OllamaWordlePolicy, filter_candidates, load_word_vocabulary,
    save_turns_histogram, summarize,
)
from wordle_env.game import score_guess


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
           "history": [{
               "guess": "salet",
               "feedback": score_guess("salet", "crane"),
           }]}
    with patch("baselines.llm_solver.urlopen", return_value=response) as call:
        policy = OllamaWordlePolicy(model="test-model", valid_words={"crane"})
        assert policy(obs) == "crane"

    request = call.call_args.args[0]
    payload = json.loads(request.data)
    assert request.full_url == "http://localhost:11434/api/chat"
    assert payload["model"] == "test-model"
    assert "salet: BYBYB" in payload["messages"][0]["content"]
    assert len(payload["messages"][0]["content"]) < 1000
    assert policy.call_usage == [{"prompt_tokens": 40, "completion_tokens": 2}]


def test_policy_retries_four_letter_or_disallowed_guesses():
    responses = [
        FakeResponse(json.dumps({
            "message": {"content": "bate"},
            "prompt_eval_count": 40,
            "eval_count": 1,
        }).encode()),
        FakeResponse(json.dumps({
            "message": {"content": "crane"},
            "prompt_eval_count": 50,
            "eval_count": 1,
        }).encode()),
    ]
    with patch("baselines.llm_solver.urlopen", side_effect=responses) as call:
        policy = OllamaWordlePolicy(valid_words={"crane"})
        assert policy({"turn": 1, "max_turns": 6, "history": []}) == "crane"

    retry_payload = json.loads(call.call_args_list[1].args[0].data)
    assert call.call_count == 2
    assert "previous response was invalid" in (
        retry_payload["messages"][0]["content"].lower()
    )
    assert len(policy.call_usage) == 2


def test_candidate_filter_applies_duplicate_letter_feedback():
    answers = ("sweet", "those", "abide", "crane")
    history = [{"guess": "eerie", "feedback": "YYBBB"}]
    assert filter_candidates(answers, history) == ("sweet",)


def test_prompt_shows_filtered_candidates_but_allows_legal_probe_guesses():
    response = FakeResponse(json.dumps({
        "message": {"content": "probe"},
        "prompt_eval_count": 40,
        "eval_count": 1,
    }).encode())
    obs = {
        "turn": 2,
        "max_turns": 6,
        "history": [{"guess": "eerie", "feedback": "YYBBB"}],
    }
    with patch("baselines.llm_solver.urlopen", return_value=response) as call:
        policy = OllamaWordlePolicy(
            valid_words={"sweet", "those", "probe"},
            answer_words={"sweet", "those"},
        )
        assert policy(obs) == "probe"

    prompt = json.loads(call.call_args.args[0].data)["messages"][0]["content"]
    assert "Possible answers consistent with all feedback so far:\nsweet" in prompt
    assert "those" not in prompt
    assert "any legal probe guess" in prompt


def test_policy_retries_with_retrieved_legal_suggestions():
    responses = [
        FakeResponse(json.dumps({
            "message": {"content": "batee"},
            "prompt_eval_count": 40,
            "eval_count": 1,
        }).encode()),
        FakeResponse(json.dumps({
            "message": {"content": "bathe"},
            "prompt_eval_count": 50,
            "eval_count": 1,
        }).encode()),
    ]
    with patch("baselines.llm_solver.urlopen", side_effect=responses) as call:
        policy = OllamaWordlePolicy(valid_words={"bathe"})
        assert policy({"turn": 1, "max_turns": 6, "history": []}) == "bathe"

    retry_payload = json.loads(call.call_args_list[1].args[0].data)
    retry_prompt = retry_payload["messages"][0]["content"]
    assert "these valid five-letter words" in retry_prompt
    assert "bathe" in retry_prompt
    assert len(retry_prompt) < 1000


def test_policy_uses_legal_fallback_after_invalid_retries():
    responses = [
        FakeResponse(json.dumps({
            "message": {"content": "batey"},
            "prompt_eval_count": 40,
            "eval_count": 1,
        }).encode())
        for _ in range(3)
    ]
    with (patch("baselines.llm_solver.urlopen", side_effect=responses),
          patch("baselines.llm_solver.tqdm.write") as warning):
        policy = OllamaWordlePolicy(
            valid_words={"bathe", "bates"}, max_attempts=3
        )
        guess = policy({"turn": 1, "max_turns": 6, "history": []})
    assert guess in policy.allowed
    assert policy.fallback_guesses == [{"response": "batey", "guess": guess}]
    assert warning.call_count == 1
    assert len(policy.call_usage) == 3


def test_saved_vocabularies_use_allowed_and_answer_lists():
    legal_words = load_word_vocabulary()
    data_dir = Path(__file__).resolve().parent.parent / "data"
    expected_legal = set(
        (data_dir / "allowed.txt").read_text(encoding="utf-8").split()
    )
    answer_words = tuple(
        (data_dir / "answers.txt").read_text(encoding="utf-8").split()
    )
    assert set(legal_words) == expected_legal
    assert set(answer_words).issubset(legal_words)
    assert all(
        len(word) == 5 and word.islower()
        for word in (*legal_words, *answer_words)
    )
    prompt = OllamaWordlePolicy(
        valid_words=legal_words, answer_words=answer_words
    )._prompt(
        {"turn": 1, "max_turns": 6, "history": []}, answer_words
    )
    assert len(prompt) < 1000
    assert "Possible answers consistent" not in prompt
    assert "train-" not in prompt
    assert "select-" not in prompt
    assert "test-" not in prompt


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
    ], fallback_guesses=1)
    assert metrics["average_turns"] == 5
    assert metrics["success_rate_pct"] == 50
    assert metrics["average_latency_seconds_per_turn"] == 0.025
    assert metrics["llm_calls"] == 4
    assert metrics["fallback_guesses"] == 1
    assert metrics["prompt_tokens"] == 100
    assert metrics["completion_tokens"] == 14
    assert metrics["monetary_cost_usd"] == 0


def test_turns_histogram_saves_png_and_counts_unsolved_games():
    results = [
        {"solved": True, "turns": 1},
        {"solved": True, "turns": 3},
        {"solved": False, "turns": 7},
    ]
    with tempfile.TemporaryDirectory() as temp_dir:
        output_path = Path(temp_dir) / "figures" / "histogram.png"
        saved_path = save_turns_histogram(
            results, output_path, split="test", model="test-model"
        )
        assert saved_path == output_path
        assert output_path.is_file()
        assert output_path.stat().st_size > 0

