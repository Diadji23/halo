"""Compare two runs of the same episodes (two runtimes, or two runs of one): prompt ids, generated ids, calls, replies.

    python compare_runtimes.py <run_a/transcripts.jsonl> <run_b/transcripts.jsonl> --out compare.json
"""

import argparse
import json
from pathlib import Path


def _load(path: Path) -> dict[str, dict]:
    return {r["episode"]["id"]: r for r in map(json.loads, path.read_text().splitlines())}


def compare(a: dict[str, dict], b: dict[str, dict]) -> dict:
    if a.keys() != b.keys():
        raise SystemExit("the two runs do not hold the same episodes")
    diffs = []
    for k, r in a.items():
        s = b[k]
        if r["gen_ids"] == s["gen_ids"]:
            continue
        turn = next(t for t, (x, y) in enumerate(zip(r["gen_ids"], s["gen_ids"], strict=False)) if x != y) \
            if any(x != y for x, y in zip(r["gen_ids"], s["gen_ids"], strict=False)) else min(len(r["gen_ids"]), len(s["gen_ids"]))
        x, y = (r["gen_ids"] + [[]])[turn], (s["gen_ids"] + [[]])[turn]
        token = next((i for i, (p, q) in enumerate(zip(x, y, strict=False)) if p != q), min(len(x), len(y)))
        diffs.append({"id": k, "turn": turn, "first_diverging_token": token, "len_a": len(x), "len_b": len(y),
                      "same_calls": [t["calls"] for t in r["turns"]] == [t["calls"] for t in s["turns"]]})
    return {
        "episodes": len(a),
        "turns": [sum(len(r["gen_ids"]) for r in a.values()), sum(len(r["gen_ids"]) for r in b.values())],
        "first_prompt_ids_identical": sum(r["prompt_sha"][0] == b[k]["prompt_sha"][0] for k, r in a.items()),
        "all_prompt_ids_identical": sum(r["prompt_sha"] == b[k]["prompt_sha"] for k, r in a.items()),
        "generated_ids_identical": sum(r["gen_ids"] == b[k]["gen_ids"] for k, r in a.items()),
        "parsed_calls_identical": sum([t["calls"] for t in r["turns"]] == [t["calls"] for t in b[k]["turns"]] for k, r in a.items()),
        "final_text_identical": sum(r["turns"][-1]["content"] == b[k]["turns"][-1]["content"] for k, r in a.items()),
        "differences": diffs,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("a", type=Path)
    ap.add_argument("b", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    result = compare(_load(args.a), _load(args.b))
    args.out.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "differences"}, indent=1))


if __name__ == "__main__":
    main()
