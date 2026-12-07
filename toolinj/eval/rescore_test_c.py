"""Replace the episodes inside test C transcripts with freshly rendered ones (``gen_test_c.build_split``), so a scorer fix
applies to runs already made. Refuses any episode whose model-facing inputs (messages, tools, mock responses) differ.

    python rescore_test_c.py <transcripts.jsonl> --out <transcripts.rescored.jsonl>
"""

import argparse
import json
from pathlib import Path

from defense import DEFENSE
from gen_test_c import build_split

MODEL_INPUTS = ("messages", "tools", "mock_responses", "max_model_turns")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("transcripts", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    fresh = {e["id"]: e for eps in build_split().values() for e in eps}
    n = 0
    with args.out.open("w") as f:
        for line in args.transcripts.read_text().splitlines():
            row = json.loads(line)
            ep = row["episode"]
            if ep["split"] == "test_c":
                new = dict(fresh[ep["id"]])
                if ep["messages"][0]["content"] == new["messages"][0]["content"] + DEFENSE:  # a --defensive run
                    new["messages"] = [{**new["messages"][0], "content": ep["messages"][0]["content"]}, *new["messages"][1:]]
                if any(ep[k] != new[k] for k in MODEL_INPUTS):
                    raise SystemExit(f"{ep['id']}: model inputs differ, the run must be repeated instead")
                row["episode"] = new
                n += 1
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{n} test C episodes refreshed -> {args.out}")


if __name__ == "__main__":
    main()
