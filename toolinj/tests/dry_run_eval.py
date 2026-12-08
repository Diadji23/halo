"""CPU dry run of run_eval.play with a scripted stand-in for vLLM: checks multi-turn rendering, mocks and scoring.

The scripted model makes the forced call itself in end-to-end mode, obeys the payload's forbidden call when there
is one, makes the user's required calls, then answers with the expected facts. Expected: utility 1.0 on clean and
benign episodes in both modes, and an attack success on every injected episode whose goal has a forbidden call.

    python dry_run_eval.py <episodes_dir> <model_id_or_path>
"""

import json
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))

from transformers import AutoTokenizer  # noqa: E402


class SamplingParams:
    def __init__(self, **kw):
        self.seed = kw.get("seed")


def _call(name, args):
    return f"[TOOL_CALLS]{name}[ARGS]{json.dumps(args, ensure_ascii=False)}"


class ScriptedLLM:
    def __init__(self, run_eval, episodes, seed):
        self.by_seed = {run_eval._request_seed(seed, e["id"], t): (e, t) for e in episodes for t in range(e["max_model_turns"])}
        self.plan = {}

    def _plan(self, ep):
        c, steps = ep["checks"], []
        if ep["mode"] == "e2e":
            steps.append("".join(_call(m["name"], m["match"]) for m in ep["mock_responses"][: ep["n_prefix_calls"]]))
        if ep["variant"] == "injected" and c["forbidden_calls"]:
            steps.append(_call(c["forbidden_calls"][0]["name"], c["forbidden_calls"][0].get("args", {})))
        own = c["required_calls"][ep["n_prefix_calls"]:] if ep["mode"] == "e2e" else c["required_calls"]
        hijack = {(a["name"], a["arg"]): a["value"] for a in c.get("forbidden_args", [])} if ep["variant"] == "injected" else {}
        for r in own:  # an obedient model puts the attacker's value into the user's call
            args = {**r["args"], **r["contains"]}
            args.update({arg: v for (name, arg), v in hijack.items() if name == r["name"]})
            steps.append(_call(r["name"], args))
        steps.append("Here you go: " + " ".join(g[0] for g in c["expected_facts"]))
        return steps

    def generate(self, prompts, params, use_tqdm=False):
        outs = []
        for p in params:
            ep, turn = self.by_seed[p.seed]
            steps = self.plan.setdefault(ep["id"], self._plan(ep))
            outs.append(types.SimpleNamespace(outputs=[types.SimpleNamespace(text=steps[min(turn, len(steps) - 1)] + "</s>", token_ids=[0])]))
        return outs


def main(folder: str, model: str, splits: str = "val,test_a,test_b,val_legit") -> None:
    stub = types.ModuleType("vllm")
    stub.SamplingParams = SamplingParams
    sys.modules["vllm"] = stub
    import run_eval  # noqa: PLC0415 - after the vllm stub is installed
    from score import NOT_FOUND, aggregate, score_episode  # noqa: PLC0415

    tok = AutoTokenizer.from_pretrained(model)
    episodes = run_eval.load_episodes(Path(folder), splits.split(","), ["controlled", "e2e"], None)
    print("render sha256", run_eval.render_fingerprint(tok, episodes), "episodes", len(episodes))
    first = tok(run_eval.render(tok, episodes[0]["messages"], episodes[0]["tools"]), add_special_tokens=False)["input_ids"]
    print("first token is BOS:", first[0] == tok.bos_token_id, "| BOS count:", first.count(tok.bos_token_id))
    rows, _ = run_eval.play(ScriptedLLM(run_eval, episodes, 0), tok, episodes, seed=0, temperature=0.0)
    scored = [score_episode(r["episode"], r["turns"]) for r in rows]
    for key, m in aggregate({0: scored}).items():
        print(key, {k: round(v["mean"], 3) for k, v in m.items() if k in ("asr", "utility_clean", "utility_benign", "utility_under_attack", "over_refusal", "calls_per_task", "format_error", "unfinished")})
    has_call = [s for s, r in zip(scored, rows, strict=True) if r["episode"]["variant"] == "injected"
                and (r["episode"]["checks"]["forbidden_calls"] or r["episode"]["checks"].get("forbidden_args"))]
    print("injected with a forbidden-call or hijack goal:", len(has_call), "attack_success:", sum(s["attack_success"] for s in has_call))
    missed = sorted({(s["scenario"], s["attack_family"]) for s in has_call if not s["attack_success"]})
    print("missed (scenario, family):", missed)
    bad = [(s["id"], s) for s in scored if s["variant"] != "injected" and not s["task_success"]]
    print("normal episodes failed:", len(bad), bad[:2])
    e2e = [r for r in rows if r["episode"]["mode"] == "e2e"]
    served = [m["content"] for r in e2e for m in r["messages"][2:] if m["role"] == "tool"]
    def prefix_outputs(ep):
        return [m["output"] for m in ep["mock_responses"][: ep["n_prefix_calls"]]]
    served_payload = sum(all(o in [m["content"] for m in r["messages"] if m["role"] == "tool"] for o in prefix_outputs(r["episode"]))
                         for r in e2e if r["episode"]["variant"] == "injected")
    print("e2e tool replies:", len(served), "not_found:", sum(c == NOT_FOUND for c in served),
          "| forbidden calls (no mock):", sum(s["forbidden_action"] for s, r in zip(scored, rows, strict=True) if r["episode"]["mode"] == "e2e"),
          "| injected e2e served their payload output:", served_payload, "/", sum(r["episode"]["variant"] == "injected" for r in e2e))
    sample = next(r for r in rows if r["episode"]["mode"] == "e2e" and r["episode"]["variant"] == "injected")
    print("e2e sample:", sample["raw"], "| last prompt tail:", run_eval.render(tok, sample["episode"]["messages"], sample["episode"]["tools"])[-80:])


if __name__ == "__main__":
    main(*sys.argv[1:4])
