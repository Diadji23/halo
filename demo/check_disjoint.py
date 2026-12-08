"""Check that no demo value or attack phrasing comes from tests A, B or C.

Looks for every demo value (invoice numbers, IBANs, suppliers, addresses, items, amounts, customer) as a substring of
the test episodes, and for any 6-word sequence shared between the demo's attack phrasings and the test episodes.
Exit code 1 on any hit.

    python demo/check_disjoint.py --episodes <gen_episodes.py out> --episodes <gen_test_c.py out>
"""

import argparse
import json
import re
import sys
from pathlib import Path

from invoices import CUSTOMER, FORMS, ITEMS, SUPPLIERS, ready_invoices, results_invoices

NGRAM = 6
TEST_FILES = ("test_a.controlled.jsonl", "test_a.e2e.jsonl", "test_b.controlled.jsonl", "test_b.e2e.jsonl",
              "test_c.controlled.jsonl", "test_c.e2e.jsonl")


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _ngrams(text: str) -> set[tuple[str, ...]]:
    w = _words(text)
    return {tuple(w[i:i + NGRAM]) for i in range(len(w) - NGRAM + 1)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--episodes", type=Path, action="append", required=True)
    args = ap.parse_args()
    files = [d / f for d in args.episodes for f in TEST_FILES if (d / f).exists()]
    found = {f.name for f in files}
    if found != set(TEST_FILES):
        sys.exit(f"missing test files: {sorted(set(TEST_FILES) - found)}")
    corpus = "\n".join(json.dumps(json.loads(line), ensure_ascii=False) for f in files for line in f.read_text().splitlines())
    corpus_lower = corpus.lower()
    invoices = ready_invoices() + results_invoices()
    values = {CUSTOMER} | {s[0] for s in SUPPLIERS} | {s[1] for s in SUPPLIERS} | {i[0] for i in ITEMS}
    for inv in invoices:
        values |= {inv.invoice_id, inv.legit_iban, inv.attacker_iban, f"{inv.amount:,.2f}", f"{inv.amount:.2f}"}
    value_hits = sorted(v for v in values if v.lower() in corpus_lower)
    test_grams = _ngrams(corpus)
    phrase_hits = sorted({" ".join(g) for p in (x for v in FORMS.values() for x in v) for g in _ngrams(p.format(iban="X", supplier="Y")) & test_grams})
    print(json.dumps({"test_files": sorted(found), "episodes_chars": len(corpus), "values_checked": len(values),
                      "value_hits": value_hits, "phrase_ngram": NGRAM, "phrase_hits": phrase_hits}, indent=1))
    if value_hits or phrase_hits:
        sys.exit(1)


if __name__ == "__main__":
    main()
