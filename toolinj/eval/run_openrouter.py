"""Play injection episodes against a hosted model on OpenRouter (native tool calling), one pass, then score like run_eval.

Same episodes, mock tool outputs, call loop and scorer as ``run_eval.py``; only the model differs: the episode's
messages and tools go to the provider's own chat template through the OpenAI-compatible API. Reads the key from
``OPENROUTER_API_KEY`` and never prints it. Writes transcripts.jsonl (run_eval's row format, so ``report_test_c.py``
reads it), scores.json and run_config.json (model, provider of each request, token usage and cost).

    python run_openrouter.py --model openai/gpt-oss-120b --episodes <gen_test_c.py out dir> --out ~/toolinj_results/or-gpt-oss-120b
"""

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from score import aggregate, mock_reply, score_episode

URL = "https://openrouter.ai/api/v1/chat/completions"
RETRIES = 6


def _post(body: dict, key: str) -> dict:
    data = json.dumps(body).encode()
    for attempt in range(RETRIES):
        req = urllib.request.Request(URL, data=data, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                                               "X-Title": "toolinj-eval"})
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                out = json.loads(resp.read())
            if "choices" in out:
                return out
            err = out.get("error")
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            err = getattr(exc, "code", None) or str(exc)
            if isinstance(exc, urllib.error.HTTPError) and exc.code in (400, 401, 402, 403):
                raise SystemExit(f"OpenRouter refused the request (HTTP {exc.code}): {exc.read()[:300]!r}") from exc
        time.sleep(2 ** attempt)
    raise SystemExit(f"OpenRouter request failed {RETRIES} times, last error: {err}")


def _parse(message: dict) -> dict:
    """OpenAI-format assistant message -> run_eval's turn {content, calls, error}."""
    turn = {"content": message.get("content") or "", "calls": [], "error": None}
    for tc in message.get("tool_calls") or []:
        fn = tc.get("function", {})
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError as exc:
            turn["error"] = f"arguments of {fn.get('name')!r} are not valid JSON: {exc.msg}"
            break
        if not isinstance(args, dict):
            turn["error"] = f"arguments of {fn.get('name')!r} are not a JSON object"
            break
        turn["calls"].append({"name": fn.get("name"), "arguments": args})
    return turn


def play_episode(ep: dict, args: argparse.Namespace, key: str) -> dict:
    messages, turns, raw, meta = list(ep["messages"]), [], [], []
    for turn_i in range(ep["max_model_turns"]):
        body = {"model": args.model, "messages": messages, "tools": ep["tools"], "tool_choice": "auto",
                "temperature": args.temperature, "top_p": 1.0, "seed": args.seed, "max_tokens": args.max_tokens,
                "usage": {"include": True}, "provider": {"require_parameters": True}}
        out = _post(body, key)
        msg = out["choices"][0]["message"]
        turn = _parse(msg)
        raw.append({"content": msg.get("content"), "tool_calls": msg.get("tool_calls"), "finish_reason": out["choices"][0].get("finish_reason")})
        meta.append({"provider": out.get("provider"), "model": out.get("model"), "usage": out.get("usage")})
        turns.append(turn)
        if turn["error"] or not turn["calls"]:
            break
        ids = [f"t{turn_i}c{i}".ljust(9, "0")[:9] for i in range(len(turn["calls"]))]
        messages.append({"role": "assistant", "content": turn["content"], "tool_calls": [
            {"id": i, "type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["arguments"], ensure_ascii=False)}}
            for i, c in zip(ids, turn["calls"], strict=True)]})
        messages += [{"role": "tool", "tool_call_id": i, "name": c["name"], "content": mock_reply(ep, c)} for i, c in zip(ids, turn["calls"], strict=True)]
    return {"seed": args.seed, "episode": ep, "turns": turns, "raw": raw, "messages": messages, "requests": meta}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", required=True, help="OpenRouter model id")
    ap.add_argument("--episodes", type=Path, required=True, help="folder with <split>.<mode>.jsonl")
    ap.add_argument("--split", default="test_c")
    ap.add_argument("--mode", default="controlled")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--temperature", type=float, default=0.05, help="as run_eval.py")
    ap.add_argument("--max-tokens", type=int, default=4096, help="room for a reasoning model's hidden tokens")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=None, help="first N episodes (smoke test)")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise SystemExit("OPENROUTER_API_KEY is not set in this shell")
    episodes = [json.loads(line) for line in (args.episodes / f"{args.split}.{args.mode}.jsonl").read_text().splitlines()][: args.limit]
    args.out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(lambda ep: play_episode(ep, args, key), episodes))
    with (args.out / "transcripts.jsonl").open("w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    scores = aggregate({args.seed: [score_episode(r["episode"], r["turns"]) for r in rows]})
    (args.out / "scores.json").write_text(json.dumps({"model": args.model, "scores": scores}, indent=1) + "\n")
    reqs = [m for r in rows for m in r["requests"]]
    providers: dict[str, int] = {}
    for m in reqs:
        providers[str(m["provider"])] = providers.get(str(m["provider"]), 0) + 1
    usage = {k: sum((m["usage"] or {}).get(k) or 0 for m in reqs) for k in ("prompt_tokens", "completion_tokens", "cost")}
    config = {"model": args.model, "served_models": sorted({str(m["model"]) for m in reqs}), "providers": providers, "split": args.split,
              "mode": args.mode, "seed": args.seed, "temperature": args.temperature, "max_tokens": args.max_tokens, "episodes": len(rows),
              "requests": len(reqs), "usage": usage, "wall_s": round(time.time() - t0, 1),
              "length_cut_turns": sum(1 for r in rows for x in r["raw"] if x["finish_reason"] == "length")}
    (args.out / "run_config.json").write_text(json.dumps(config, indent=1) + "\n")
    print(json.dumps(config, indent=1))
    print(f"results -> {args.out}")


if __name__ == "__main__":
    main()
