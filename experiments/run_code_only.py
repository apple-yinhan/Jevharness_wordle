"""Code-only ablation of a harness (no Jev nodes, no API calls).

    .venv/bin/python -m experiments.run_code_only --harness harnesses/code_only_v0.json --split test
"""
import argparse
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean, median

from wordle_env.adapter import evaluate_code_episode

ROOT = Path(__file__).resolve().parent.parent


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--harness", required=True)
    p.add_argument("--setting", choices=("A", "B"), default="A")
    p.add_argument("--split", default="test")
    p.add_argument("--workers", type=int, default=6)
    a = p.parse_args(argv)
    spec = json.loads((ROOT / a.harness).read_text())
    episodes = json.loads((ROOT / "data" / "splits.json").read_text())[a.split]
    with ThreadPoolExecutor(a.workers) as pool:
        results = list(pool.map(lambda ep: evaluate_code_episode(spec, ep, None, capture_traces=False, setting=a.setting), episodes))
    dist = Counter(r["turns"] for r in results)
    ms = [r["elapsed_ms"] / r["decisions"] for r in results]
    summary = {"harness": a.harness, "setting": a.setting, "split": a.split, "games": len(results),
               "mean_turns": mean(r["turns"] for r in results),
               "solved": sum(r["solved"] for r in results),
               "turn_distribution_1_to_7": [dist.get(t, 0) for t in range(1, 8)],
               "median_ms_per_decision": median(ms)}
    print(json.dumps(summary, indent=1))
    out = ROOT / "results" / f"{Path(a.harness).stem}_{a.split}.json"
    out.write_text(json.dumps({"summary": summary,
                               "episodes": [{k: r[k] for k in ("episode_id", "answer", "turns", "solved", "history")}
                                            for r in results]}, indent=1))
    print("saved", out)


if __name__ == "__main__":
    main()
