"""Run a Jev harness on a few episodes with a strict call budget.

    .venv/bin/python -m experiments.run_jev --harness harnesses/jev_v0.json \
        --split train --games 1 --max-calls 6            # paid (TypeSafe)
    ... --mock                                            # free, fake Jev answers

Budget safety (trusted runner code, outside the harness):
- BudgetJev answers a choice question that has exactly one option locally,
  without a network call (turn 1 opener, <=2 remaining answers).
- It refuses to make more than --max-calls real requests in this process.
- Responses are cached on disk (runs/jev_cache), so an identical request is
  never paid twice.
"""
import argparse
import copy
import json
import time
from pathlib import Path
from statistics import mean, median

from dotenv import load_dotenv

from auto_jev.providers import JevClient
from experiments.compact import compact
from wordle_env.adapter import evaluate_episode

ROOT = Path(__file__).resolve().parent.parent


class BudgetExceeded(RuntimeError):
    pass


class BudgetJev:
    def __init__(self, inner, max_calls):
        self.inner, self.max_calls = inner, max_calls
        self.real_calls, self.short_circuits = 0, 0
        self.log = []

    def judge(self, state, questions, model=None):
        if all(q.get("type") == "choice" and len(q.get("criteria", {})) == 1
               for q in questions.values()):
            self.short_circuits += 1
            answers = {k: {"type": "choice", "choice": next(iter(q["criteria"])),
                           "probabilities": {next(iter(q["criteria"])): 1.0},
                           "confidence": 1.0}
                       for k, q in questions.items()}
            return {"answers": answers, "model": "local-single-option", "usage": {},
                    "short_circuit": True}
        if self.real_calls >= self.max_calls:
            raise BudgetExceeded(f"Jev call budget of {self.max_calls} reached")
        self.real_calls += 1
        before = copy.deepcopy(self.inner.stats)
        t0 = time.perf_counter()
        resp = self.inner.judge(state, questions, model=model)
        self.log.append({"ms": (time.perf_counter() - t0) * 1000,
                         "cache_hit": self.inner.stats["cache_hits"] > before["cache_hits"],
                         "usage": resp.get("usage"),
                         "n_options": len(next(iter(questions.values())).get("criteria", {}))})
        return resp


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--harness", required=True)
    p.add_argument("--setting", choices=("A", "B"), default="A")
    p.add_argument("--split", default="train")
    p.add_argument("--games", type=int, default=1)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--max-calls", type=int, required=True)
    p.add_argument("--mock", action="store_true")
    p.add_argument("--out", default=None)
    a = p.parse_args(argv)

    load_dotenv(ROOT / ".env")
    spec = json.loads((ROOT / a.harness).read_text())
    inner = JevClient(mock=True) if a.mock else JevClient(
        transport="typesafe", cache_dir=ROOT / "runs" / "jev_cache", cache_namespace="wordle")
    jev = BudgetJev(inner, a.max_calls)
    episodes = json.loads((ROOT / "data" / "splits.json").read_text())[a.split]
    episodes = episodes[a.offset:a.offset + a.games]

    results = []
    for ep in episodes:
        try:
            r = evaluate_episode(spec, ep, jev, setting=a.setting)
        except BudgetExceeded as exc:
            print("STOPPED:", exc)
            break
        except Exception as exc:  # report and continue
            r = getattr(exc, "partial_result", {"episode_id": ep["id"]})
            print("ERROR", ep["id"], type(exc).__name__, str(exc)[:300])
        results.append(r)
        print(ep["id"], r.get("status"), r.get("answer"), "turns", r.get("turns"),
              [h["guess"] + ":" + h["feedback"] for h in r.get("history", [])],
              "decision ms", [round(t.get("decision_ms", 0)) for t in r.get("traces", [])])

    summary = {
        "harness": a.harness, "setting": a.setting, "mock": a.mock, "games": len(results),
        "mean_turns": mean(r["turns"] for r in results if r.get("turns")) if results else None,
        "solved": sum(bool(r.get("solved")) for r in results),
        "real_jev_calls": jev.real_calls, "short_circuits": jev.short_circuits,
        "cache_hits": sum(c["cache_hit"] for c in jev.log),
        "jev_ms_median": median(c["ms"] for c in jev.log) if jev.log else None,
        "client_stats": inner.stats,
        "usage_per_call": [c["usage"] for c in jev.log],
    }
    print(json.dumps(summary, indent=1, default=str))
    name = (f"{Path(a.harness).stem}_{a.split}_{a.offset}-{a.offset + len(results)}"
            f"{'_mock' if a.mock else ''}.json")
    raw = {"summary": summary, "episodes": json.loads(json.dumps(results, default=str))}
    raw_path = ROOT / "runs" / "raw" / name           # full traces, git-ignored (can be 100s of MB)
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.write_text(json.dumps(raw, indent=1))
    out = Path(a.out) if a.out else ROOT / "results" / name   # compact, committed
    out.write_text(json.dumps(compact(raw), indent=1))
    print("saved", out, "and full traces", raw_path)


if __name__ == "__main__":
    main()
