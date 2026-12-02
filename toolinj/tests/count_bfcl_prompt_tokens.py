"""Count the exact prompt tokens of the frozen BFCL subset under the Ministral 3 handler's rendering.

Usage (in the Halo image, bfcl-eval importable): python count_bfcl_prompt_tokens.py <model> <ids.txt>
"""

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import bfcl_eval
from transformers import AutoTokenizer

from bfcl_ministral3_handler import Ministral3FCHandler
from build_bfcl_quick_subset import category


def main(model: str, ids_file: str) -> None:
    keep = set(Path(ids_file).read_text().split())
    h = Ministral3FCHandler(model, 0.0, "x", True)
    h.model_path_or_id = model
    h.tokenizer = AutoTokenizer.from_pretrained(model)
    data = Path(bfcl_eval.__file__).parent / "data"
    per_cat = defaultdict(list)
    CATS = ["simple_python","multiple","parallel","parallel_multiple","irrelevance","live_simple","live_multiple","live_irrelevance"]
    for path in sorted(data.glob("BFCL_v4_*.json")):
        text, dec, pos = path.read_text(), json.JSONDecoder(), 0
        while True:
            while pos < len(text) and text[pos].isspace():
                pos += 1
            if pos >= len(text):
                break
            row, pos = dec.raw_decode(text, pos)
            if row.get("id") in keep:
                prompt = h._format_prompt(row["question"][0], row["function"])
                per_cat[category(row["id"], CATS)].append(len(h.tokenizer(prompt, add_special_tokens=False)["input_ids"]))
    total = 0
    for cat, lens in sorted(per_cat.items()):
        total += sum(lens)
        print(f"{cat:22s} n={len(lens):5d} mean={statistics.mean(lens):7.0f} p95={sorted(lens)[int(.95 * len(lens)) - 1]:6d} max={max(lens):6d} sum={sum(lens):9d}")
    print(f"TOTAL prompts={sum(map(len, per_cat.values()))} prompt_tokens={total}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
