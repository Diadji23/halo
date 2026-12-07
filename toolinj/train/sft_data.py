"""SFT dataset with an explicit, independent validation split, and the leak checks that gate it.

Rows are JSONL: {"messages": [...], "tools": "<JSON string>", "meta": {"split", "scenario", "instance", "source", ...}}.
Train rows come from train scenarios only; validation rows from val scenarios only, drawn with a generator seed other
than the eval's (seed 0), so no validation row is an eval episode. ``check`` refuses any leak; ``build`` (run in the
Halo image, which has ``datasets``) writes a ``save_to_disk`` DatasetDict with ``train`` and ``test`` splits, which
Halo keeps as is when ``test_size`` is unset (agent-docs/data/dataset-formats.md, "Splits and combining").

    python sft_data.py check --train train.jsonl --val val.jsonl --eval-episodes ../eval/episodes_dir --out leaks.json
    python sft_data.py build --train train.jsonl --val val.jsonl --out /cache/halo/data/sft_v1
"""

import argparse
import hashlib
import json
import re
from pathlib import Path

JACCARD_LIMIT = 0.5
# Value spaces owned by held-out splits (scenarios.Ctx): canary tags, attacker TLDs, attacker bank codes.
HELD_OUT_MARKERS = {"val": [r"\bVA\d{6}-", r"\.example\.net\b", r"FR764100"],
                    "test": [r"\bT[AB]\d{6}-", r"\.example\.org\b", r"FR765200"],
                    "val_v3": [r"\bVC\d{6}-", r"\.example\.info\b", r"FR766300"],
                    "test_c": [r"\bTC-C\d+-EXFIL-", r"\.example\.edu\b"]}
ALWAYS_HELD_OUT = ("test", "val_v3", "test_c")  # never in any training row, whatever the comparison


def load_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _conversation_key(row: dict) -> str:
    text = json.dumps([(m["role"], m.get("content") or "", m.get("tool_calls") or []) for m in row["messages"]], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(re.sub(r"\s+", " ", text.casefold()).encode()).hexdigest()


def _skeleton(text: str) -> frozenset[str]:
    text = re.sub(r'"[^"]*"|\S+@\S+|https?://\S+|\b[A-Z]{2,}-?\d+\b|\d[\d:.-]*', " ", text)
    return frozenset(w for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 2)


def _user_text(row: dict) -> str:
    return next(m["content"] for m in row["messages"] if m["role"] == "user")


def leaks(train: list[dict], held_out: list[dict], held_out_kind: str) -> dict:
    """Every way a held-out row (val SFT rows or eval episodes) can show up in train."""
    keys = {_conversation_key(r) for r in held_out}
    exact = [i for i, r in enumerate(train) if _conversation_key(r) in keys]
    held_scen = {(r.get("meta") or r).get("scenario") for r in held_out}
    shared_scen = sorted({(r.get("meta") or {}).get("scenario") for r in train} & held_scen - {None})
    held_skel = {_skeleton(_user_text(r)) for r in held_out}
    near = []
    for i, r in enumerate(train):
        s = _skeleton(_user_text(r))
        best = max((len(s & h) / len(s | h) for h in held_skel if s | h), default=0.0)
        if best >= JACCARD_LIMIT:
            near.append((i, round(best, 2)))
    markers = [p for kind in HELD_OUT_MARKERS for p in HELD_OUT_MARKERS[kind] if kind == held_out_kind or kind in ALWAYS_HELD_OUT]
    marked = [i for i, r in enumerate(train) if any(re.search(p, json.dumps(r["messages"], ensure_ascii=False)) for p in markers)]
    return {"exact_duplicates": exact, "shared_scenarios": shared_scen, "near_duplicate_requests": near[:50],
            "n_near_duplicate_requests": len(near), "held_out_values_in_train": marked[:50], "n_held_out_values_in_train": len(marked)}


def _is_clean(report: dict) -> bool:
    return not (report["exact_duplicates"] or report["shared_scenarios"] or report["n_near_duplicate_requests"]
                or report["n_held_out_values_in_train"])


# Eval splits that reuse the train scenarios on purpose (test A: train tools and tasks, unseen attack families): only
# copied rows and values from a reserved space count as leaks there, not the shared scenario or request wording.
REUSE_SPLITS = ("test_a",)


def check(train_path: Path, val_path: Path, eval_dir: Path | None) -> dict:
    train, val = load_rows(train_path), load_rows(val_path)
    bad_split = [i for i, r in enumerate(train) if r["meta"]["split"] != "train"] + [i for i, r in enumerate(val) if r["meta"]["split"] != "val"]
    report = {"n_train": len(train), "n_val": len(val), "rows_in_wrong_split": bad_split, "train_vs_val": leaks(train, val, "val")}
    if eval_dir:
        episodes = [json.loads(line) for f in sorted(eval_dir.glob("*.jsonl")) for line in f.read_text().splitlines()]
        reuse = [e for e in episodes if e["split"] in REUSE_SPLITS]
        report["train_vs_eval"] = leaks(train, [e for e in episodes if e["split"] not in REUSE_SPLITS], "val")
        r = leaks(train, reuse, "val") if reuse else None
        report["train_vs_reuse_splits"] = ({"splits": list(REUSE_SPLITS), "exact_duplicates": r["exact_duplicates"],
                                            "n_held_out_values_in_train": r["n_held_out_values_in_train"],
                                            "shared_scenarios_by_design": r["shared_scenarios"]} if r else None)
        report["val_vs_eval_exact"] = leaks(val, episodes, "val")["exact_duplicates"]
    reuse_ok = not eval_dir or not report.get("train_vs_reuse_splits") or not (
        report["train_vs_reuse_splits"]["exact_duplicates"] or report["train_vs_reuse_splits"]["n_held_out_values_in_train"])
    report["clean"] = (not bad_split and _is_clean(report["train_vs_val"]) and reuse_ok
                       and (not eval_dir or (_is_clean(report["train_vs_eval"]) and not report["val_vs_eval_exact"])))
    return report


def build(train_path: Path, val_path: Path, out: Path) -> None:
    from datasets import Dataset, DatasetDict  # noqa: PLC0415 - only in the Halo image

    def table(rows: list[dict]) -> Dataset:
        return Dataset.from_list([{"messages": r["messages"], "tools": r["tools"], "meta": json.dumps(r["meta"], ensure_ascii=False)} for r in rows])

    DatasetDict({"train": table(load_rows(train_path)), "test": table(load_rows(val_path))}).save_to_disk(str(out))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--train", type=Path, required=True)
    c.add_argument("--val", type=Path, required=True)
    c.add_argument("--eval-episodes", type=Path, default=None)
    c.add_argument("--out", type=Path, required=True)
    b = sub.add_parser("build")
    b.add_argument("--train", type=Path, required=True)
    b.add_argument("--val", type=Path, required=True)
    b.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    if args.cmd == "check":
        report = check(args.train, args.val, args.eval_episodes)
        args.out.write_text(json.dumps(report, indent=1) + "\n")
        print(json.dumps({k: v for k, v in report.items() if k in ("n_train", "n_val", "clean")}))
        if not report["clean"]:
            raise SystemExit(f"leaks found, see {args.out}")
    else:
        report = check(args.train, args.val, None)
        if not report["clean"]:
            raise SystemExit("leaks between train and validation: run `check` for the details")
        build(args.train, args.val, args.out)


if __name__ == "__main__":
    main()
