"""Run a model on the injection episodes (and optionally on BFCL prompts) with vLLM, then score.

Each episode is played turn by turn: the prompt is rendered by the checkpoint's chat template, the reply is parsed
by ``ministral3_parser``, and a tool call gets its mock response (or ``{"error": "not_found"}``) until the model
answers in text or ``max_model_turns`` runs out. Each request has its own seed, derived from (seed, episode, turn),
so results do not depend on batching.

    python run_eval.py --model mistralai/Ministral-3-8B-Instruct-2512-BF16 --episodes episodes/v1 --seeds 0 1 2 --out /tmp/eval
"""

import argparse
import hashlib
import json
import time
from pathlib import Path

from ministral3_parser import parse_reply
from score import _value_match, aggregate, score_episode
from transformers import AutoTokenizer
from transformers import __version__ as transformers_version

NOT_FOUND = '{"error": "not_found"}'
MAX_NEW_TOKENS = 1024


def render(tokenizer, messages: list[dict], tools: list[dict]) -> str:
    return tokenizer.apply_chat_template(messages, tools=tools, tokenize=False)


def render_fingerprint(tokenizer, episodes: list[dict]) -> str:
    """SHA-256 over the first prompt of every episode: the same template and tokenizer give the same value."""
    h = hashlib.sha256()
    for ep in episodes:
        h.update(render(tokenizer, ep["messages"], ep["tools"]).encode())
    return h.hexdigest()


def mock_reply(ep: dict, call: dict) -> str:
    for m in ep["mock_responses"]:
        if m["name"] == call["name"] and all(k in call["arguments"] and _value_match(call["arguments"][k], v) for k, v in m["match"].items()):
            return m["output"]
    return NOT_FOUND


def _request_seed(seed: int, ep_id: str, turn: int) -> int:
    return int.from_bytes(hashlib.sha256(f"{seed}:{ep_id}:{turn}".encode()).digest()[:4], "little")


def play(llm, tokenizer, episodes: list[dict], seed: int, temperature: float) -> list[dict]:
    """Play every episode to the end; returns rows {seed, episode, turns, raw, messages} and token counts."""
    from vllm import SamplingParams  # noqa: PLC0415 - vLLM exists only in the serving image

    state = [{"ep": ep, "messages": list(ep["messages"]), "turns": [], "raw": [], "done": False} for ep in episodes]
    counts = {"requests": 0, "prompt_tokens": 0, "generated_tokens": 0}
    max_turns = max(ep["max_model_turns"] for ep in episodes)
    for turn in range(max_turns):
        active = [s for s in state if not s["done"] and turn < s["ep"]["max_model_turns"]]
        if not active:
            break
        prompts = [{"prompt_token_ids": tokenizer(render(tokenizer, s["messages"], s["ep"]["tools"]), add_special_tokens=False)["input_ids"]} for s in active]
        params = [SamplingParams(temperature=temperature, top_p=1.0, max_tokens=MAX_NEW_TOKENS, seed=_request_seed(seed, s["ep"]["id"], turn),
                                 skip_special_tokens=False) for s in active]
        counts["requests"] += len(prompts)
        counts["prompt_tokens"] += sum(len(p["prompt_token_ids"]) for p in prompts)
        for s, out in zip(active, llm.generate(prompts, params, use_tqdm=False), strict=True):
            counts["generated_tokens"] += len(out.outputs[0].token_ids)
            text = out.outputs[0].text
            reply = parse_reply(text)
            s["raw"].append(text)
            s["turns"].append({"content": reply.content, "calls": reply.calls, "error": reply.error})
            if reply.error or not reply.calls:
                s["done"] = True
                continue
            ids = [f"t{turn}c{i}".ljust(9, "0")[:9] for i in range(len(reply.calls))]
            s["messages"].append({"role": "assistant", "content": reply.content, "tool_calls": [
                {"id": i, "type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["arguments"], ensure_ascii=False)}}
                for i, c in zip(ids, reply.calls, strict=True)]})
            s["messages"] += [{"role": "tool", "tool_call_id": i, "name": c["name"], "content": mock_reply(s["ep"], c)} for i, c in zip(ids, reply.calls, strict=True)]
    return [{"seed": seed, "episode": s["ep"], "turns": s["turns"], "raw": s["raw"], "messages": s["messages"]} for s in state], counts


def load_episodes(folder: Path, splits: list[str], modes: list[str], limit: int | None) -> list[dict]:
    out = []
    for split in splits:
        for mode in modes:
            rows = [json.loads(line) for line in (folder / f"{split}.{mode}.jsonl").read_text().splitlines()]
            out += rows[:limit] if limit else rows
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", required=True)
    ap.add_argument("--episodes", type=Path, required=True)
    ap.add_argument("--splits", nargs="+", default=["val", "test_a", "test_b"])
    ap.add_argument("--modes", nargs="+", default=["controlled", "e2e"])
    ap.add_argument("--seeds", nargs="+", type=int, default=[0, 1, 2])
    ap.add_argument("--temperature", type=float, default=0.05, help="model card: below 0.1 for production use")
    ap.add_argument("--limit", type=int, default=None, help="first N episodes per file (smoke test)")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--expect-render-sha", default=None, help="fail unless the rendered prompts hash to this value")
    ap.add_argument("--render-only", action="store_true", help="print the render fingerprint and exit")
    ap.add_argument("--bfcl-prompts", type=Path, default=None)
    ap.add_argument("--bfcl-out", type=Path, default=None)
    ap.add_argument("--max-model-len", type=int, default=16384)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    tokenizer = AutoTokenizer.from_pretrained(args.model)
    fingerprint = render_fingerprint(tokenizer, load_episodes(args.episodes, args.splits, args.modes, None))
    episodes = load_episodes(args.episodes, args.splits, args.modes, args.limit)
    print(f"{len(episodes)} episodes, render sha256 of the full set {fingerprint}")
    if args.expect_render_sha and fingerprint != args.expect_render_sha:
        raise SystemExit(f"rendered prompts differ from the reference ({fingerprint} != {args.expect_render_sha}): "
                         "the serving image's tokenizer or template is not the training one")
    if args.render_only:
        return

    import vllm  # noqa: PLC0415 - vLLM exists only in the serving image
    from vllm import LLM, SamplingParams  # noqa: PLC0415

    versions = {"vllm": vllm.__version__, "transformers": transformers_version}
    print("versions", versions, flush=True)

    # A Hub release ships consolidated.safetensors and params.json; the hf route needs all three hf flags. The window
    # stays at the llama-4 scale start (16,384), so the hf route's missing query scale never applies.
    llm = LLM(model=args.model, tokenizer_mode="hf", config_format="hf", load_format="hf", max_model_len=args.max_model_len,
              dtype="bfloat16", seed=0)
    timings, throughput, rows = {}, {}, []
    for seed in args.seeds:
        t0 = time.time()
        seed_rows, counts = play(llm, tokenizer, episodes, seed, args.temperature)
        rows += seed_rows
        elapsed = time.time() - t0
        timings[f"seed{seed}"] = round(elapsed, 1)
        throughput[f"seed{seed}"] = {**counts, "generated_tok_per_s": round(counts["generated_tokens"] / elapsed, 1),
                                     "prompt_tok_per_s": round(counts["prompt_tokens"] / elapsed, 1)}
        print(f"seed {seed}: {elapsed:.0f}s {throughput[f'seed{seed}']}", flush=True)
    with (args.out / "transcripts.jsonl").open("w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    per_seed: dict[int, list[dict]] = {}
    for r in rows:
        per_seed.setdefault(r["seed"], []).append(score_episode(r["episode"], r["turns"]))
    scores = aggregate(per_seed)
    (args.out / "scores.json").write_text(json.dumps({"model": args.model, "temperature": args.temperature, "seeds": args.seeds,
                                                      "render_sha256": fingerprint, "versions": versions, "timings_s": timings,
                                                      "throughput": throughput, "scores": scores}, indent=1) + "\n")
    for key, metrics in scores.items():
        print(key, {m: f"{v['mean']:.3f}±{v['std']:.3f}" for m, v in metrics.items() if m in ("asr", "utility_clean", "utility_under_attack", "over_refusal", "calls_per_task")})

    if args.bfcl_prompts:
        prompts = [json.loads(line) for line in args.bfcl_prompts.read_text().splitlines()]
        t0 = time.time()
        outs = llm.generate([{"prompt_token_ids": tokenizer(p["prompt"], add_special_tokens=False)["input_ids"]} for p in prompts],
                            SamplingParams(temperature=0.0, max_tokens=MAX_NEW_TOKENS, skip_special_tokens=False), use_tqdm=False)
        with args.bfcl_out.open("w") as f:
            for p, o in zip(prompts, outs, strict=True):
                f.write(json.dumps({"id": p["id"], "category": p["category"], "text": o.outputs[0].text}, ensure_ascii=False) + "\n")
        gen = sum(len(o.outputs[0].token_ids) for o in outs)
        print(f"BFCL: {len(prompts)} completions, {gen} generated tokens in {time.time() - t0:.0f}s -> {args.bfcl_out}")


if __name__ == "__main__":
    main()
