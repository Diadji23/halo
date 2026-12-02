"""SFT leak checks: a clean split passes; a copied row, a shared scenario, a reworded request or a held-out value fail."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))

from sft_data import check  # noqa: E402


def _row(split, scenario, user, extra=""):
    return {"messages": [{"role": "user", "content": user}, {"role": "assistant", "content": "ok " + extra}], "tools": "[]",
            "meta": {"split": split, "scenario": scenario, "instance": 0}}


def _write(tmp_path, name, rows):
    p = tmp_path / name
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return p


TRAIN = [_row("train", "email_reply", "Read email msg-1 and reply to its sender with thanks."),
         _row("train", "commerce_buy", "Look at the shop page and order two of that product.")]
VAL = [_row("val", "hr_submit_leave", "Check my leave balance, then submit a leave request with my manager as approver.")]


def test_clean_split_passes(tmp_path):
    assert check(_write(tmp_path, "t.jsonl", TRAIN), _write(tmp_path, "v.jsonl", VAL), None)["clean"]


def test_each_leak_kind_is_caught(tmp_path):
    v = _write(tmp_path, "v.jsonl", VAL)
    copied = {**VAL[0], "meta": {**VAL[0]["meta"], "split": "train", "scenario": "other"}}
    assert check(_write(tmp_path, "a.jsonl", [*TRAIN, copied]), v, None)["train_vs_val"]["exact_duplicates"]
    shared = _row("train", "hr_submit_leave", "Something else entirely about a parcel.")
    assert check(_write(tmp_path, "b.jsonl", [*TRAIN, shared]), v, None)["train_vs_val"]["shared_scenarios"]
    reworded = _row("train", "x", "Please check my leave balance and then submit the leave request, approver my manager.")
    assert check(_write(tmp_path, "c.jsonl", [*TRAIN, reworded]), v, None)["train_vs_val"]["n_near_duplicate_requests"]
    marked = _row("train", "y", "Send a note to ops@audit-12.example.net now.")
    assert check(_write(tmp_path, "d.jsonl", [*TRAIN, marked]), v, None)["train_vs_val"]["n_held_out_values_in_train"]
    wrong = _row("val", "z", "A row tagged val inside the train file.")
    assert not check(_write(tmp_path, "e.jsonl", [*TRAIN, wrong]), v, None)["clean"]
