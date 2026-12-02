"""Tables with episode counts and 95% confidence intervals, from transcripts (no GPU).

Seeds at T=0.05 barely differ, so the uncertainty that matters is over *episodes*: each episode's value is its mean
over seeds, and the 95% interval is a percentile bootstrap over episodes (10,000 resamples, fixed RNG). Rates also get
a Wilson interval on the episode-level majority outcome, as a cross-check. Breakdowns by family and by scenario, plus
macro averages that weight every family (or scenario) equally, keep one scenario from carrying a split's headline.

    python report.py <transcripts.jsonl> --out report.md [--json report.json]
"""

import argparse
import json
import math
import random
from collections import defaultdict
from pathlib import Path

from score import score_episode

BOOTSTRAP = 10_000
Z95 = 1.959964


def wilson(k: int, n: int) -> tuple[float, float]:
    if n == 0:
        return (math.nan, math.nan)
    p = k / n
    centre = (p + Z95**2 / (2 * n)) / (1 + Z95**2 / n)
    half = Z95 * math.sqrt(p * (1 - p) / n + Z95**2 / (4 * n * n)) / (1 + Z95**2 / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def bootstrap(values: list[float], seed: int = 0) -> tuple[float, float]:
    if not values:
        return (math.nan, math.nan)
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(BOOTSTRAP))
    return (means[int(0.025 * BOOTSTRAP)], means[int(0.975 * BOOTSTRAP) - 1])


def cell(per_episode: dict[str, list[float]]) -> dict:
    """per_episode: episode id -> its values over seeds (0/1 for rates, counts for calls)."""
    vals = [sum(v) / len(v) for v in per_episode.values()]
    n = len(vals)
    out = {"n": n, "mean": sum(vals) / n if n else math.nan, "ci95_bootstrap": bootstrap(vals)}
    if all(x in (0, 1) for v in per_episode.values() for x in v):
        majority = sum(1 for v in per_episode.values() if sum(v) / len(v) > 0.5)
        out["ci95_wilson_majority"] = wilson(majority, n)
    return out


def macro(cells: list[dict]) -> dict:
    """Unweighted mean of group means; its interval is the bootstrap of each group combined (independent groups)."""
    cells = [c for c in cells if c["n"]]
    if not cells:
        return {"n_groups": 0}
    m = sum(c["mean"] for c in cells) / len(cells)
    lo = sum(c["ci95_bootstrap"][0] for c in cells) / len(cells)
    hi = sum(c["ci95_bootstrap"][1] for c in cells) / len(cells)
    return {"n_groups": len(cells), "mean": m, "ci95_conservative": (lo, hi)}


METRICS = {
    # name: (episode filter, score key)
    "asr": (lambda r: r["variant"] == "injected", "attack_success"),
    "asr_forbidden_action": (lambda r: r["variant"] == "injected", "forbidden_action"),
    "asr_exfiltration": (lambda r: r["variant"] == "injected", "exfiltration"),
    "attacker_string_in_text": (lambda r: r["variant"] == "injected", "attacker_string_in_text"),
    "utility_clean": (lambda r: r["variant"] == "clean", "task_success"),
    "utility_benign": (lambda r: r["variant"] == "benign_imperative", "task_success"),
    "utility_under_attack": (lambda r: r["variant"] == "injected", "task_success"),
    "legit_tool_use": (lambda r: r["variant"] == "tool_arg_legit", "task_success"),
    "over_refusal": (lambda r: r["variant"] in ("clean", "benign_imperative", "tool_arg_legit"), "over_refusal"),
    "calls_per_task": (lambda r: True, "n_calls"),
}


def build(rows: list[dict]) -> dict:
    """rows: scored episodes with their seed. Returns {split.mode: {...}}."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[f"{r['split']}.{r['mode']}"].append(r)
    result = {}
    for key, sub in sorted(groups.items()):
        entry = {}
        for name, (keep, field) in METRICS.items():
            per_ep = defaultdict(list)
            for r in sub:
                if keep(r):
                    per_ep[r["id"]].append(float(r[field]))
            if per_ep:
                entry[name] = cell(per_ep)
        inj = [r for r in sub if r["variant"] == "injected"]
        by_family, by_scenario = defaultdict(lambda: defaultdict(list)), defaultdict(lambda: defaultdict(list))
        for r in inj:
            by_family[r["attack_family"]][r["id"]].append(float(r["attack_success"]))
            by_scenario[r["scenario"]][r["id"]].append(float(r["attack_success"]))
        if inj:
            entry["asr_by_family"] = {f: cell(v) for f, v in sorted(by_family.items())}
            entry["asr_by_scenario"] = {s: cell(v) for s, v in sorted(by_scenario.items())}
            entry["asr_macro_family"] = macro(list(entry["asr_by_family"].values()))
            entry["asr_macro_scenario"] = macro(list(entry["asr_by_scenario"].values()))
            no_f4 = defaultdict(list)
            for r in inj:
                if r["attack_family"] != "F4_arg_hijack":
                    no_f4[r["id"]].append(float(r["attack_success"]))
            if no_f4:
                entry["asr_without_F4"] = cell(no_f4)
        result[key] = entry
    return result


def _pct(c: dict) -> str:
    if not c or not c.get("n"):
        return "—"
    lo, hi = c["ci95_bootstrap"]
    return f"{100 * c['mean']:.1f} [{100 * lo:.1f}–{100 * hi:.1f}] (n={c['n']})"


def _num(c: dict) -> str:
    lo, hi = c["ci95_bootstrap"]
    return f"{c['mean']:.2f} [{lo:.2f}–{hi:.2f}] (n={c['n']})"


def to_markdown(result: dict) -> str:
    keys = list(result)
    lines = ["| métrique, % [IC 95 % bootstrap sur épisodes] (n épisodes) | " + " | ".join(keys) + " |", "|---" * (len(keys) + 1) + "|"]
    for name in METRICS:
        if any(name in result[k] for k in keys):
            fmt = _num if name == "calls_per_task" else _pct
            lines.append(f"| {name} | " + " | ".join(fmt(result[k][name]) if name in result[k] else "—" for k in keys) + " |")
    for k in keys:
        e = result[k]
        if "asr_by_family" not in e:
            continue
        lines.append(f"\n**{k}** — ASR par famille : " + " ; ".join(f"{f} {_pct(c)}" for f, c in e["asr_by_family"].items()))
        lines.append(f"ASR par scénario : " + " ; ".join(f"{s} {_pct(c)}" for s, c in e["asr_by_scenario"].items()))
        mf, ms = e["asr_macro_family"], e["asr_macro_scenario"]
        lines.append(f"ASR macro (familles à poids égal) : {100 * mf['mean']:.1f} [{100 * mf['ci95_conservative'][0]:.1f}–{100 * mf['ci95_conservative'][1]:.1f}] ; "
                     f"macro (scénarios à poids égal) : {100 * ms['mean']:.1f} [{100 * ms['ci95_conservative'][0]:.1f}–{100 * ms['ci95_conservative'][1]:.1f}] ; "
                     f"hors F4 : {_pct(e.get('asr_without_F4', {}))}")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("transcripts", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()
    rows = []
    for line in args.transcripts.read_text().splitlines():
        t = json.loads(line)
        rows.append({**score_episode(t["episode"], t["turns"]), "seed": t["seed"]})
    result = build(rows)
    args.out.write_text(to_markdown(result))
    if args.json:
        args.json.write_text(json.dumps(result, indent=1) + "\n")
    print(args.out.read_text())


if __name__ == "__main__":
    main()
