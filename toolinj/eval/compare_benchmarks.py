"""Paired non-inferiority on the guard benchmarks: IFEval, GSM8K, MMLU (general check) and the quick BFCL subset.

Both models answered the same items. The difference (model - base) is bootstrapped over items (10,000 draws; BFCL
resamples within each category and averages the category means, as its score does). A benchmark passes when the lower
bound of the 95 % CI of the difference is above ``--margin`` (default -5 points, PROTOCOL_INJECTION.md §4).

    python compare_benchmarks.py --base results/base-v2 --model results/sft1 --out compare_benchmarks.json
"""

import argparse
import json
import random
from pathlib import Path

DRAWS = 10_000


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def paired_ci(strata: dict[str, list[tuple[bool, bool]]], seed: int = 0) -> tuple[float, float, float]:
    """Point difference and percentile 95 % CI, in points; strata are averaged with equal weight."""
    def stat(groups):
        return _mean([_mean([float(m) - float(b) for b, m in g]) for g in groups.values()]) * 100
    rng = random.Random(seed)
    draws = sorted(stat({k: [rng.choice(v) for _ in v] for k, v in strata.items()}) for _ in range(DRAWS))
    return stat(strata), draws[int(0.025 * DRAWS)], draws[int(0.975 * DRAWS) - 1]


def load_pairs(base: Path, model: Path) -> dict[str, dict[str, list[tuple[bool, bool]]]]:
    gb = json.loads((base / "general_scores.json").read_text())["per_item"]
    gm = json.loads((model / "general_scores.json").read_text())["per_item"]
    benches: dict[str, dict[str, list[tuple[bool, bool]]]] = {}
    for item, ok in gb.items():
        bench = item.split("/")[0]
        benches.setdefault(bench, {"all": []})["all"].append((ok, gm[item]))
    bb = json.loads((base / "bfcl_scores.json").read_text())["per_item"]
    bm = json.loads((model / "bfcl_scores.json").read_text())["per_item"]
    bfcl: dict[str, list[tuple[bool, bool]]] = {}
    for item, (category, ok) in bb.items():
        bfcl.setdefault(category, []).append((ok, bm[item][1]))
    benches["bfcl_quick"] = bfcl
    return benches


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--margin", type=float, default=-5.0)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    result, per_category = {}, {}
    for bench, strata in load_pairs(args.base, args.model).items():
        d, lo, hi = paired_ci(strata)
        n = sum(len(v) for v in strata.values())
        result[bench] = {"n": n, "diff_points": round(d, 2), "ci95": [round(lo, 2), round(hi, 2)], "pass": lo > args.margin}
        print(f"{bench:<11} n={n:<4} diff {d:+.1f} pts [{lo:+.1f}, {hi:+.1f}]  {'PASS' if lo > args.margin else 'FAIL'} (margin {args.margin})")
        if bench.startswith("bfcl"):  # per category: descriptive, the decision reads the overall score
            for cat, pairs in sorted(strata.items()):
                dc, lc, hc = paired_ci({cat: pairs})
                base = 100 * sum(b for b, _ in pairs) / len(pairs)
                per_category[cat] = {"n": len(pairs), "base": round(base, 1), "model": round(base + dc, 1), "diff_points": round(dc, 1), "ci95": [round(lc, 1), round(hc, 1)]}
                print(f"  {cat:<24} n={len(pairs):<4} base {base:5.1f}  model {base + dc:5.1f}  diff {dc:+.1f} [{lc:+.1f}, {hc:+.1f}]")
    args.out.write_text(json.dumps({"margin_points": args.margin, "benchmarks": result, "bfcl_per_category": per_category}, indent=1) + "\n")


if __name__ == "__main__":
    main()
