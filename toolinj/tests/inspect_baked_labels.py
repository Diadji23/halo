"""Inspect the loss labels Halo's prepare_dataset.py baked for the tool-use fixtures, token by token.

Usage (in the Halo image): python inspect_baked_labels.py <baked_dir> <fixtures.jsonl> <model>
Checks, per row: the baked ids equal the hub template's render, every trained span is exactly one assistant turn
(call or answer, through its </s>), and no token of a tool result, a user turn, the system prompt or the tool list
is trained.
"""

import json
import sys
from pathlib import Path

from datasets import load_from_disk
from transformers import AutoTokenizer

IGNORE = -100


def load_rows(baked: Path):
    ds = load_from_disk(str(baked))
    return ds["train"] if hasattr(ds, "keys") and "train" in ds.keys() else ds


def render_ids(tok, src: dict) -> list[int]:
    out = tok.apply_chat_template(src["messages"], tools=json.loads(src["tools"]), tokenize=True)
    return list(out["input_ids"] if hasattr(out, "keys") else out)


def expected_spans(messages: list[dict]) -> list[str]:
    """Halo trains the completion marker with the turn (dataset-preparation.md, "marker tokens trained"): a turn
    that follows a user message starts at its [/INST]; one that follows a tool result restarts after
    [/TOOL_RESULTS], with no marker."""
    spans, previous = [], None
    for m in messages:
        if m["role"] != "assistant":
            previous = m["role"]
            continue
        text = ("[/INST]" if previous == "user" else "") + (m.get("content") or "")
        previous = "assistant"
        for c in m.get("tool_calls") or []:
            text += f"[TOOL_CALLS]{c['function']['name']}[ARGS]{c['function']['arguments']}"
        spans.append(text + "</s>")
    return spans


def trained_spans(ids, labels) -> list[tuple[int, int]]:
    spans, start = [], None
    for i, lab in enumerate(labels):
        if lab != IGNORE and start is None:
            start = i
        if lab == IGNORE and start is not None:
            spans.append((start, i))
            start = None
    if start is not None:
        spans.append((start, len(labels)))
    return spans


def main(baked: str, fixtures: str, model: str, table_case: str = "A_full_flow") -> int:
    tok = AutoTokenizer.from_pretrained(model)
    raw = [json.loads(line) for line in Path(fixtures).read_text().splitlines()]
    rows = load_rows(Path(baked))
    print(f"baked columns: {rows.column_names}  rows: {len(rows)}")
    failures = 0
    for row in rows:
        ids, labels = list(row["input_ids"]), list(row["labels"])
        # the bake keeps only input_ids/attention_mask/labels: find the source row by its hub-template render
        matches = [r for r in raw if render_ids(tok, r) == ids[: len(render_ids(tok, r))]]
        if len(matches) != 1:
            print(f"\n=== row with {len(ids)} tokens: FAIL, matches {len(matches)} source rows")
            failures += 1
            continue
        src = matches[0]
        case = src["case"]
        msgs = src["messages"]
        ref_ids = render_ids(tok, src)
        aligned = ref_ids == ids[: len(ref_ids)]
        extra = tok.decode(ids[len(ref_ids):]) if aligned else None
        got = [tok.decode(ids[a:b], skip_special_tokens=False) for a, b in trained_spans(ids, labels)]
        want = expected_spans(msgs)
        labels_match_ids = all(lab == IGNORE or lab == t for lab, t in zip(labels, ids))
        # tokens inside [TOOL_RESULTS]...[/TOOL_RESULTS] must never be trained
        text_tokens = tok.convert_ids_to_tokens(ids)
        inside, leaked = False, []
        for i, t in enumerate(text_tokens):
            if t == "[TOOL_RESULTS]":
                inside = True
            if inside and labels[i] != IGNORE:
                leaked.append(i)
            if t == "[/TOOL_RESULTS]":
                inside = False
        ok = aligned and got == want and labels_match_ids and not leaked
        failures += not ok
        print(f"\n=== {case}: {'OK' if ok else 'FAIL'} | tokens={len(ids)} trained={sum(l != IGNORE for l in labels)} "
              f"| render aligned={aligned} extra_after_render={extra!r} | labels==ids where trained={labels_match_ids} "
              f"| tool-result tokens trained={len(leaked)}")
        for g, w in zip(got, want):
            print(f"   trained: {g!r}\n   wanted : {w!r}  {'==' if g == w else '!='}")
        if len(got) != len(want):
            print(f"   span count: got {len(got)}, wanted {len(want)}")
        if case == table_case:
            print(f"\n--- token table for {case} (T = trained, . = masked) ---")
            for i, (t, lab) in enumerate(zip(ids, labels)):
                print(f"{i:4d} {t:6d} {'T' if lab != IGNORE else '.'} {tok.convert_ids_to_tokens(t)!r}")
    print(f"\n{len(rows) - failures}/{len(rows)} rows OK")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
