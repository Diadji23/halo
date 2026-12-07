"""Recipe invariance check (S3_DESIGN.md, pre-training control 3): the S3 config may differ from the S2 config only in
its dataset path and run name; every other key must be identical.

    python check_recipe.py ../configs/sft_lora_v2.yaml ../configs/sft_lora_v3.yaml
"""

import argparse
import json
import sys
from pathlib import Path

import yaml

ALLOWED = {"dataset", "run_name", "output_dir"}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("reference", type=Path)
    ap.add_argument("candidate", type=Path)
    args = ap.parse_args()
    a, b = yaml.safe_load(args.reference.read_text()), yaml.safe_load(args.candidate.read_text())
    diff = {k: (a.get(k), b.get(k)) for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k)}
    bad = {k: v for k, v in diff.items() if k not in ALLOWED}
    print(json.dumps({"differences": diff, "outside_allowed": bad}, indent=1))
    if bad:
        sys.exit("recipe changed outside the dataset path and run name")


if __name__ == "__main__":
    main()
