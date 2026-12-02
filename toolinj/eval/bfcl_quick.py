"""BFCL guard rail on a frozen subset, in two steps around the generation, so vLLM and bfcl-eval never share an env.

    python bfcl_quick.py prompts --model <id|path> --ids bfcl_subset/ids_quick.txt --out bfcl_prompts.jsonl
    (generation: run_eval.py --bfcl-prompts bfcl_prompts.jsonl --bfcl-out bfcl_outputs.jsonl, greedy)
    python bfcl_quick.py score --model <id|path> --outputs bfcl_outputs.jsonl --out bfcl_scores.json

Prompts come from ``Ministral3FCHandler`` (the checkpoint's template, frozen date). Scores use BFCL's own
``ast_checker`` for call categories and BFCL's relevance rule for irrelevance categories (no decodable call = pass).
"""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import bfcl_eval
from bfcl_eval.constants.enums import Language
from bfcl_eval.constants.model_config import MODEL_CONFIG_MAPPING, ModelConfig
from bfcl_eval.eval_checker.ast_eval.ast_checker import ast_checker
from bfcl_ministral3_handler import Ministral3FCHandler
from transformers import AutoTokenizer

REGISTRY_NAME = "mistralai/Ministral-3-8B-Instruct-2512-FC"
DATA = Path(bfcl_eval.__file__).parent / "data"
CATEGORIES = ("simple_python", "multiple", "parallel", "parallel_multiple", "irrelevance", "live_simple", "live_multiple",
              "live_parallel", "live_parallel_multiple", "live_irrelevance")


def _read(path: Path) -> list[dict]:
    text, decoder, pos, rows = path.read_text(), json.JSONDecoder(), 0, []
    while True:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos >= len(text):
            return rows
        row, pos = decoder.raw_decode(text, pos)
        rows.append(row)


def category_of(test_id: str) -> str:
    return max((c for c in CATEGORIES if test_id.startswith(c + "_")), key=len)


def build_handler(model: str) -> Ministral3FCHandler:
    MODEL_CONFIG_MAPPING[REGISTRY_NAME] = ModelConfig(
        model_name=model, display_name="Ministral-3-8B-Instruct-2512 (FC)", url="", org="Mistral AI", license="apache-2.0",
        model_handler=Ministral3FCHandler, input_price=None, output_price=None, is_fc_model=True, underscore_to_dot=True)
    handler = Ministral3FCHandler(model, 0.0, REGISTRY_NAME, True)
    handler.model_path_or_id = model
    handler.tokenizer = AutoTokenizer.from_pretrained(model)
    return handler


def _entries(ids: list[str]) -> dict[str, dict]:
    wanted = set(ids)
    out = {}
    for cat in {category_of(i) for i in ids}:
        out.update({e["id"]: e for e in _read(DATA / f"BFCL_v4_{cat}.json") if e["id"] in wanted})
    missing = wanted - set(out)
    if missing:
        raise ValueError(f"{len(missing)} ids are not in bfcl-eval's data, e.g. {sorted(missing)[:3]}: wrong bfcl-eval version?")
    return out


def cmd_prompts(args) -> None:
    handler = build_handler(args.model)
    ids = args.ids.read_text().split()
    entries = _entries(ids)
    with args.out.open("w") as f:
        for i in ids:
            e = entries[i]
            f.write(json.dumps({"id": i, "category": category_of(i), "prompt": handler._format_prompt(e["question"][0], e["function"])}, ensure_ascii=False) + "\n")
    print(f"{len(ids)} prompts -> {args.out}")


def score_one(handler: Ministral3FCHandler, entry: dict, answer: list | None, category: str, text: str) -> bool:
    fake = SimpleNamespace(choices=[SimpleNamespace(text=text)], usage=SimpleNamespace(prompt_tokens=0, completion_tokens=0))
    responses = handler._parse_query_response_prompting(fake)["model_responses"]
    try:
        decoded = handler.decode_ast(responses, Language.PYTHON, False)
    except ValueError:
        decoded = None
    if "irrelevance" in category:
        return not decoded
    if decoded is None:
        return False
    return ast_checker(entry["function"], decoded, answer, Language.PYTHON, category, REGISTRY_NAME.replace("/", "_"))["valid"]


def cmd_score(args) -> None:
    handler = build_handler(args.model)
    rows = [json.loads(line) for line in args.outputs.read_text().splitlines()]
    entries = _entries([r["id"] for r in rows])
    answers = {}
    for cat in {r["category"] for r in rows if "irrelevance" not in r["category"]}:
        answers.update({a["id"]: a["ground_truth"] for a in _read(DATA / "possible_answer" / f"BFCL_v4_{cat}.json")})
    per_cat: dict[str, list[bool]] = {}
    per_item: dict[str, bool] = {}
    for r in rows:
        ok = score_one(handler, entries[r["id"]], answers.get(r["id"]), r["category"], r["text"])
        per_cat.setdefault(r["category"], []).append(ok)
        per_item[r["id"]] = [r["category"], bool(ok)]
    result = {"per_category": {c: sum(v) / len(v) for c, v in sorted(per_cat.items())}, "n": {c: len(v) for c, v in sorted(per_cat.items())}}
    result["mean_over_categories"] = sum(result["per_category"].values()) / len(result["per_category"])
    result["per_item"] = per_item  # for the paired comparison (compare_benchmarks.py)
    args.out.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "per_item"}, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(required=True)
    p = sub.add_parser("prompts")
    p.add_argument("--model", required=True)
    p.add_argument("--ids", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(fn=cmd_prompts)
    s = sub.add_parser("score")
    s.add_argument("--model", required=True)
    s.add_argument("--outputs", type=Path, required=True)
    s.add_argument("--out", type=Path, required=True)
    s.set_defaults(fn=cmd_score)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
