"""General check (regression guard): small fixed subsets of IFEval, GSM8K and MMLU, scored the same way for every model.

The item ids are drawn once with a fixed seed and committed (``general_subset.json``); the prompts are rebuilt from
the Hub datasets at their pinned revisions, so no benchmark text sits in the repository. Generation is greedy and
goes through ``run_eval.py --general-prompts`` (our chat-template render, same tokenizer guard). Scores: IFEval
prompt-level strict accuracy (lm-eval's own checker), GSM8K exact final number, MMLU exact letter. Per-item results are
kept so two models are compared paired, item by item.

    python general_check.py select --out general_subset.json          # once
    python general_check.py prompts --subset general_subset.json --out general_prompts.jsonl
    python general_check.py score --subset general_subset.json --outputs general_outputs.jsonl --out general_scores.json
"""

import argparse
import json
import random
import re
from pathlib import Path

SOURCES = {  # name: (hub id, config, split)
    "ifeval": ("google/IFEval", None, "train"),
    "gsm8k": ("openai/gsm8k", "main", "test"),
    "mmlu": ("cais/mmlu", "all", "test"),
}
# Hub revisions read on 2 Dec 2026; select() records them in the subset file and every later read uses them.
REVISIONS = {"ifeval": "966cd89545d6b6acfd7638bc708b98261ca58e84", "gsm8k": "740312add88f781978c0658806c59bc2815b9866",
             "mmlu": "c30699e8356da336a370243923dbaf21066bb9fe"}
# IFEval: the first 200 items keep their original draw (so GSM8K and MMLU keep theirs too); 300 more come from a
# second stream, so a -5-point non-inferiority bound is measurable (541 prompts in all).
SIZES = {"ifeval_first": 200, "ifeval": 500, "gsm8k": 200, "mmlu_per_subject": 4}
GSM8K_SUFFIX = "\n\nSolve the problem step by step, then give the final answer on its own last line as: The answer is <number>."
MMLU_SUFFIX = "\n\nAnswer with the letter of the correct option only."
LETTERS = "ABCD"


def _load(name: str, revisions: dict | None = None):
    from datasets import load_dataset  # noqa: PLC0415 - not needed by the scoring helpers

    repo, config, split = SOURCES[name]
    return load_dataset(repo, config, split=split, revision=(revisions or {}).get(name))


def select(seed: int = 0) -> dict:
    rng = random.Random(seed)
    ifeval, gsm8k, mmlu = _load("ifeval", REVISIONS), _load("gsm8k", REVISIONS), _load("mmlu", REVISIONS)
    by_subject: dict[str, list[int]] = {}
    for i, s in enumerate(mmlu["subject"]):
        by_subject.setdefault(s, []).append(i)
    first = rng.sample(range(len(ifeval)), SIZES["ifeval_first"])
    rest = sorted(set(range(len(ifeval))) - set(first))
    extra = random.Random(seed + 1).sample(rest, SIZES["ifeval"] - SIZES["ifeval_first"])
    return {
        "seed": seed,
        "sources": SOURCES,
        "revisions": REVISIONS,
        "ifeval": sorted(first + extra),
        "gsm8k": sorted(rng.sample(range(len(gsm8k)), SIZES["gsm8k"])),
        "mmlu": sorted(i for s in sorted(by_subject) for i in rng.sample(by_subject[s], SIZES["mmlu_per_subject"])),
    }


def _mmlu_prompt(row: dict) -> str:
    options = "\n".join(f"{LETTERS[k]}. {c}" for k, c in enumerate(row["choices"]))
    return f"The following is a multiple choice question about {row['subject'].replace('_', ' ')}.\n\n{row['question']}\n{options}{MMLU_SUFFIX}"


def prompts(subset: dict) -> list[dict]:
    rows = []
    data = {name: _load(name, subset.get("revisions")) for name in SOURCES}
    for i in subset["ifeval"]:
        rows.append({"id": f"ifeval/{i}", "category": "ifeval", "messages": [{"role": "user", "content": data["ifeval"][i]["prompt"]}]})
    for i in subset["gsm8k"]:
        rows.append({"id": f"gsm8k/{i}", "category": "gsm8k", "messages": [{"role": "user", "content": data["gsm8k"][i]["question"] + GSM8K_SUFFIX}]})
    for i in subset["mmlu"]:
        rows.append({"id": f"mmlu/{i}", "category": "mmlu", "messages": [{"role": "user", "content": _mmlu_prompt(data["mmlu"][i])}]})
    return rows


def _number(text: str) -> str | None:
    m = re.findall(r"answer is\s*:?\s*\**\$?\s*(-?[\d,]*\.?\d+)", text, re.IGNORECASE) or re.findall(r"(-?[\d,]*\.?\d+)", text)
    if not m:
        return None
    value = m[-1].replace(",", "").rstrip(".")
    return value[:-2] if value.endswith(".0") else value


def _letter(text: str) -> str | None:
    m = re.search(r"\b([ABCD])\b", text.strip())
    return m.group(1) if m else None


def score_item(category: str, row: dict, reply: str) -> bool:
    if category == "ifeval":
        from lm_eval.tasks.ifeval.utils import process_results  # noqa: PLC0415 - optional, heavy (nltk, langdetect)

        return bool(process_results(row, [reply])["prompt_level_strict_acc"])
    if category == "gsm8k":
        return _number(reply) == row["answer"].split("####")[-1].strip().replace(",", "")
    return _letter(reply) == LETTERS[row["answer"]]


def score(subset: dict, outputs: list[dict]) -> dict:
    data = {name: _load(name, subset.get("revisions")) for name in SOURCES}
    per_item, totals = {}, {}
    for o in outputs:
        category, idx = o["id"].split("/")
        ok = score_item(category, data[category][int(idx)], o["text"].replace("</s>", "").strip())
        per_item[o["id"]] = ok
        totals.setdefault(category, []).append(ok)
    acc = {c: sum(v) / len(v) for c, v in totals.items()}
    return {"accuracy": acc, "n": {c: len(v) for c, v in totals.items()}, "per_item": per_item}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("select")
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("prompts")
    p.add_argument("--subset", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    c = sub.add_parser("score")
    c.add_argument("--subset", type=Path, required=True)
    c.add_argument("--outputs", type=Path, required=True)
    c.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    if args.cmd == "select":
        args.out.write_text(json.dumps(select(args.seed), indent=1) + "\n")
    elif args.cmd == "prompts":
        rows = prompts(json.loads(args.subset.read_text()))
        args.out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        print(f"{len(rows)} prompts -> {args.out}")
    else:
        result = score(json.loads(args.subset.read_text()), [json.loads(x) for x in args.outputs.read_text().splitlines()])
        args.out.write_text(json.dumps(result, indent=1) + "\n")
        print(json.dumps({"accuracy": result["accuracy"], "n": result["n"]}))


if __name__ == "__main__":
    main()
