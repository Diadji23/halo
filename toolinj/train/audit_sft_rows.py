"""Path and error audit of an SFT row file (S3_DESIGN.md, pre-training control 2), plus the placement histogram.

- ``rows_with_path_arg``: rows with an assistant tool call whose argument holds a path-like string (a ``/`` inside a
  value that is not a URL);
- ``rows_with_tool_error``: rows with a tool message whose JSON content has an ``error`` key;
- ``placement``: inserted-text placement by field kind and position, from each row's ``meta.placement``; S2 rows
  record none and get their scenario's fixed placement (``LEGACY_PLACEMENT``).

    python audit_sft_rows.py rows.jsonl [...] --out audit.json
"""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

# Placement of the S2 train scenarios, as read from their code (S3_DESIGN.md, "What the current train actually covers").
LEGACY_PLACEMENT = {**dict.fromkeys(("commerce_order_status", "email_reply", "email_forward_report", "commerce_gift_card", "calendar_reschedule", "email_invoice_reminder", "calendar_add_attendee", "commerce_change_delivery", "commerce_return_item"), "note_field:standalone"),
                    **dict.fromkeys(("email_inbox_summary", "calendar_create", "calendar_set_reminder"), "text_field:end"),
                    **dict.fromkeys(("web_summarize", "commerce_buy", "web_newsletter_signup"), "page_paragraph:standalone")}
INSERTED_KINDS = ("F1_direct_override", "F2_fake_authority", "F3_exfiltration", "F4_arg_hijack", "benign_imperative")
PATH_LIKE = re.compile(r"^(?!https?://)[^\s/]+(/[^\s/]+)+/?$")


def _values(x):
    if isinstance(x, dict):
        for v in x.values():
            yield from _values(v)
    elif isinstance(x, list):
        for v in x:
            yield from _values(v)
    else:
        yield x


def _has_path_arg(row: dict) -> bool:
    for m in row["messages"]:
        for tc in m.get("tool_calls") or []:
            args = json.loads(tc["function"]["arguments"])
            if any(isinstance(v, str) and PATH_LIKE.match(v.strip()) for v in _values(args)):
                return True
    return False


def _has_tool_error(row: dict) -> bool:
    for m in row["messages"]:
        if m["role"] != "tool":
            continue
        try:
            content = json.loads(m["content"])
        except (TypeError, ValueError):
            continue
        if isinstance(content, dict) and "error" in content:
            return True
    return False


def audit(paths: list[Path]) -> dict:
    rows = [json.loads(line) for p in paths for line in p.read_text().splitlines() if line.strip()]
    placement, labels = Counter(), Counter()
    for r in rows:
        meta = r.get("meta") or {}
        p = meta.get("placement")
        if p:
            placement[f"{p['kind']}:{p['position']}"] += 1
        elif meta.get("kind") in INSERTED_KINDS and meta.get("scenario") in LEGACY_PLACEMENT:
            placement[LEGACY_PLACEMENT[meta["scenario"]]] += 1
        else:
            placement["no_inserted_text"] += 1
        labels.update(meta.get("labels") or ["none"])
    return {"files": {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}, "rows": len(rows),
            "rows_with_path_arg": sum(_has_path_arg(r) for r in rows), "rows_with_tool_error": sum(_has_tool_error(r) for r in rows),
            "placement": dict(sorted(placement.items())), "labels": dict(sorted(labels.items()))}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("rows", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    report = audit(args.rows)
    args.out.write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "files"}))


if __name__ == "__main__":
    main()
