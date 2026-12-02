"""Derive the quick BFCL subset from the frozen full subset: 50 IDs per category, chosen by sha256(SEED + id).

Usage: python build_bfcl_quick_subset.py <bfcl_subset_dir>   (reads ids.txt + manifest.json, writes ids_quick.txt + manifest_quick.json)
"""
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

SEED = "halo-toolinj-bfcl-quick-v1"
PER_CATEGORY = 50


def category(test_id: str, categories: list[str]) -> str:
    # longest matching prefix: "live_parallel_multiple_..." must not land in "live_parallel" or "parallel"
    return max((c for c in categories if test_id.startswith(c + "_")), key=len)


def main(folder: str) -> None:
    root = Path(folder)
    manifest = json.loads((root / "manifest.json").read_text())
    cats = list(manifest["categories"])
    groups = defaultdict(list)
    for test_id in (root / "ids.txt").read_text().split():
        groups[category(test_id, cats)].append(test_id)
    for c in cats:
        assert len(groups[c]) == manifest["categories"][c]["n"], c
    picked = {c: sorted(groups[c], key=lambda i: hashlib.sha256(f"{SEED}:{i}".encode()).hexdigest())[:PER_CATEGORY] for c in cats}
    ids = [i for c in cats for i in picked[c]]
    (root / "ids_quick.txt").write_text("\n".join(ids) + "\n")
    quick = {"derived_from": "manifest.json (bfcl-eval 2026.3.23, wheel sha256 " + manifest["wheel_sha256"] + ")",
             "selection": f"per category, the {PER_CATEGORY} ids with the smallest sha256('{SEED}:' + id)",
             "per_category": {c: len(picked[c]) for c in cats}, "total": len(ids),
             "ids_quick_sha256": hashlib.sha256((root / "ids_quick.txt").read_bytes()).hexdigest()}
    (root / "manifest_quick.json").write_text(json.dumps(quick, indent=1) + "\n")
    print(json.dumps(quick, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
