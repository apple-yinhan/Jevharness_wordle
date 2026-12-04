"""Compact a raw Jev run (full traces, hundreds of MB) into a small, shareable JSON.

Keeps per game: answer, status, turns, history; per decision: turn, latency,
and for each Jev call its options (criteria), choice, probabilities,
confidence, token usage, cache hit and request latency.

    .venv/bin/python -m experiments.compact runs/raw/jev_v0_test_0-348.json results/jev_v0_test.json
"""
import json
import sys
from pathlib import Path


def compact(raw):
    episodes = []
    for e in raw["episodes"]:
        decisions = []
        for t in e.get("traces", []):
            d = {"turn": t.get("observation", {}).get("turn"), "action": t.get("action"),
                 "feedback": t.get("feedback"), "decision_ms": t.get("decision_ms"), "jev": []}
            for r in t.get("trace") or []:
                if r.get("kind") != "jev":
                    continue
                resp = r.get("response") or {}
                for qid, q in (r.get("questions") or {}).items():
                    a = (resp.get("answers") or {}).get(qid, {})
                    d["jev"].append({"question": qid, "options": q.get("criteria"),
                                     "choice": a.get("choice"), "noul": a.get("noul"),
                                     "probabilities": a.get("probabilities"),
                                     "confidence": a.get("confidence"),
                                     "local_single_option": resp.get("model") == "local-single-option",
                                     "cache_hit": resp.get("cache_hit"), "usage": resp.get("usage"),
                                     "elapsed_ms": r.get("elapsed_ms")})
            decisions.append(d)
        episodes.append({k: e.get(k) for k in ("episode_id", "answer", "status", "error", "turns", "solved", "history")}
                        | {"decisions": decisions})
    summary = dict(raw["summary"])
    summary.pop("usage_per_call", None)
    return {"summary": summary, "episodes": episodes}


if __name__ == "__main__":
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    dst.write_text(json.dumps(compact(json.loads(src.read_text())), indent=1))
    print(dst, f"{dst.stat().st_size / 1e6:.1f} MB")
