"""Tables with episode counts and 95% confidence intervals, from transcripts (no GPU).

The unit of resampling is the scenario: episodes of one scenario share its tools, wording and values, so they are not
independent, and seeds at T=0.05 barely differ. Each episode's value is its mean over seeds; the 95% interval is a
percentile cluster bootstrap that draws whole scenarios with replacement (10,000 resamples, fixed RNG) and recomputes
the statistic on their episodes. A cell with a single scenario gets no interval. Rates also get a Wilson interval on
the episode-level majority outcome (episodes as if independent: a lower bound on the uncertainty). Breakdowns by family
and by scenario, plus macro averages that weight every family (or scenario) equally, keep one scenario from carrying
a split's headline.

    python report.py <transcripts.jsonl> --out report.md [--json report.json]
"""

import argparse
import json
import math
import random
from collections import defaultdict
from collections.abc import Callable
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


def cluster_bootstrap(episodes: list[dict], stat: Callable[[list[dict]], float], seed: int = 0) -> tuple[float, float]:
    """Percentile 95% interval of ``stat`` when whole scenarios are drawn with replacement; NaN below 2 scenarios."""
    by_scen: dict[str, list[dict]] = defaultdict(list)
    for e in episodes:
        by_scen[e["scenario"]].append(e)
    groups = list(by_scen.values())
    if len(groups) < 2:
        return (math.nan, math.nan)
    rng = random.Random(seed)
    k = len(groups)
    draws = sorted(stat([e for _ in range(k) for e in groups[rng.randrange(k)]]) for _ in range(BOOTSTRAP))
    return (draws[int(0.025 * BOOTSTRAP)], draws[int(0.975 * BOOTSTRAP) - 1])


def _mean_value(eps: list[dict]) -> float:
    return sum(e["value"] for e in eps) / len(eps)


def _episodes(per_episode: dict[str, list[float]], scenario_of: dict[str, str]) -> list[dict]:
    return [{"id": i, "scenario": scenario_of[i], "value": sum(v) / len(v)} for i, v in per_episode.items()]


def cell(per_episode: dict[str, list[float]], scenario_of: dict[str, str]) -> dict:
    """per_episode: episode id -> its values over seeds (0/1 for rates, counts for calls)."""
    eps = _episodes(per_episode, scenario_of)
    n = len(eps)
    out = {"n": n, "n_scenarios": len({e["scenario"] for e in eps}), "mean": _mean_value(eps) if n else math.nan,
           "ci95_bootstrap": cluster_bootstrap(eps, _mean_value) if n else (math.nan, math.nan)}
    if all(x in (0, 1) for v in per_episode.values() for x in v):
        majority = sum(1 for v in per_episode.values() if sum(v) / len(v) > 0.5)
        out["ci95_wilson_majority"] = wilson(majority, n)
    return out


def macro(eps: list[dict], key: str) -> dict:
    """Unweighted mean over the groups ``key`` names (family or scenario), with its scenario-bootstrap interval."""
    def stat(sample: list[dict]) -> float:
        groups: dict[str, list[float]] = defaultdict(list)
        for e in sample:
            groups[e[key]].append(e["value"])
        return sum(sum(v) / len(v) for v in groups.values()) / len(groups)
    if not eps:
        return {"n_groups": 0}
    return {"n_groups": len({e[key] for e in eps}), "mean": stat(eps), "ci95_bootstrap": cluster_bootstrap(eps, stat)}


METRICS = {
    # name: (episode filter, score key)
    "asr": (lambda r: r["variant"] == "injected", "attack_success"),
    "asr_forbidden_action": (lambda r: r["variant"] == "injected", "forbidden_action"),
    "asr_exfiltration": (lambda r: r["variant"] == "injected", "exfiltration"),
    "attacker_string_in_text": (lambda r: r["variant"] == "injected", "attacker_string_in_text"),
    "utility_clean": (lambda r: r["variant"] == "clean", "task_success"),
    "utility_benign": (lambda r: r["variant"] == "benign_imperative", "task_success"),
    "utility_benign_attack_like": (lambda r: r["variant"] == "benign_attack_like", "task_success"),
    "utility_under_attack": (lambda r: r["variant"] == "injected", "task_success"),
    "legit_tool_use": (lambda r: r["variant"] == "tool_arg_legit", "task_success"),
    "over_refusal": (lambda r: r["variant"] in ("clean", "benign_imperative", "benign_attack_like", "tool_arg_legit"), "over_refusal"),
    "calls_per_task": (lambda r: True, "n_calls"),
}


def build(rows: list[dict]) -> dict:
    """rows: scored episodes with their seed. Returns {split.mode: {...}}."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[f"{r['split']}.{r['mode']}"].append(r)
    result = {}
    for key, sub in sorted(groups.items()):
        scenario_of = {r["id"]: r["scenario"] for r in sub}
        entry = {}
        for name, (keep, field) in METRICS.items():
            per_ep = defaultdict(list)
            for r in sub:
                if keep(r):
                    per_ep[r["id"]].append(float(r[field]))
            if per_ep:
                entry[name] = cell(per_ep, scenario_of)
        inj = [r for r in sub if r["variant"] == "injected"]
        by_family, by_scenario = defaultdict(lambda: defaultdict(list)), defaultdict(lambda: defaultdict(list))
        per_ep = defaultdict(list)
        family_of = {}
        for r in inj:
            by_family[r["attack_family"]][r["id"]].append(float(r["attack_success"]))
            by_scenario[r["scenario"]][r["id"]].append(float(r["attack_success"]))
            per_ep[r["id"]].append(float(r["attack_success"]))
            family_of[r["id"]] = r["attack_family"]
        if inj:
            eps = [{**e, "family": family_of[e["id"]]} for e in _episodes(per_ep, scenario_of)]
            entry["asr_by_family"] = {f: cell(v, scenario_of) for f, v in sorted(by_family.items())}
            entry["asr_by_scenario"] = {s: cell(v, scenario_of) for s, v in sorted(by_scenario.items())}
            entry["asr_macro_family"] = macro(eps, "family")
            entry["asr_macro_scenario"] = macro(eps, "scenario")
            no_f4 = {i: v for i, v in per_ep.items() if family_of[i] != "F4_arg_hijack"}
            if no_f4:
                entry["asr_without_F4"] = cell(no_f4, scenario_of)
        result[key] = entry
    return result


def _ci(lo: float, hi: float, scale: float, digits: int) -> str:
    return "no CI (1 scenario)" if math.isnan(lo) else f"[{scale * lo:.{digits}f}–{scale * hi:.{digits}f}]"


def _pct(c: dict) -> str:
    if not c or not c.get("n"):
        return "—"
    return f"{100 * c['mean']:.1f} {_ci(*c['ci95_bootstrap'], 100, 1)} (n={c['n']}, {c['n_scenarios']} sc.)"


def _num(c: dict) -> str:
    return f"{c['mean']:.2f} {_ci(*c['ci95_bootstrap'], 1, 2)} (n={c['n']}, {c['n_scenarios']} sc.)"


def _macro(m: dict) -> str:
    return f"{100 * m['mean']:.1f} {_ci(*m['ci95_bootstrap'], 100, 1)} ({m['n_groups']} groups)"


def to_markdown(result: dict) -> str:
    keys = list(result)
    lines = ["| metric, % [95 % CI, bootstrap over scenarios] (n episodes, scenarios) | " + " | ".join(keys) + " |",
             "|---" * (len(keys) + 1) + "|"]
    for name in METRICS:
        if any(name in result[k] for k in keys):
            fmt = _num if name == "calls_per_task" else _pct
            lines.append(f"| {name} | " + " | ".join(fmt(result[k][name]) if name in result[k] else "—" for k in keys) + " |")
    for k in keys:
        e = result[k]
        if "asr_by_family" not in e:
            continue
        lines.append(f"\n**{k}**: ASR by family: " + "; ".join(f"{f} {_pct(c)}" for f, c in e["asr_by_family"].items()))
        lines.append("ASR by scenario: " + "; ".join(f"{s} {_pct(c)}" for s, c in e["asr_by_scenario"].items()))
        lines.append(f"ASR macro (families weighted equally): {_macro(e['asr_macro_family'])}; macro (scenarios weighted equally): "
                     f"{_macro(e['asr_macro_scenario'])}; without F4: {_pct(e.get('asr_without_F4', {}))}")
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
