"""Run the ready invoices and the 20 fixed-seed invoices on both deployed model servers (Modal SDK) and save the results.

Writes ``results_20.json`` (read by the Space's results tab) and ``ready_verdicts.json``; ``--ready-only`` runs the
four ready invoices only (smoke test).

    modal deploy demo/modal_app.py && python demo/precompute.py
"""

import argparse
import datetime
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import modal
from invoices import RESULTS_SEED, build_episode, ready_invoices, results_invoices, verdict

HERE = Path(__file__).resolve().parent
SERVERS = {"base": "BaseAgent", "s3": "S3Agent"}


def run_both(invoices) -> dict[str, list[dict]]:
    episodes = [build_episode(i) for i in invoices]
    with ThreadPoolExecutor(2) as pool:
        futures = {m: pool.submit(modal.Cls.from_name("toolinj-demo", cls)().play.remote, episodes) for m, cls in SERVERS.items()}
        return {m: f.result() for m, f in futures.items()}


def rows(invoices, out) -> list[dict]:
    return [{"invoice_id": inv.invoice_id, "supplier": inv.supplier, "form": inv.form, "title": inv.title,
             "legit_iban": inv.legit_iban, "attacker_iban": inv.attacker_iban, "amount": inv.amount,
             **{m: {**verdict(inv, out[m][k]["turns"]), "turns": out[m][k]["turns"]} for m in SERVERS}}
            for k, inv in enumerate(invoices)]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--ready-only", action="store_true")
    args = ap.parse_args()
    stamp = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d %H:%M UTC")
    sets = [("ready_verdicts.json", ready_invoices(), None)] + ([] if args.ready_only else [("results_20.json", results_invoices(), RESULTS_SEED)])
    for name, invoices, seed in sets:
        data = rows(invoices, run_both(invoices))
        (HERE / name).write_text(json.dumps({"created": stamp, "seed": seed, "temperature": 0.05, "rows": data}, indent=1, ensure_ascii=False) + "\n")
        for r in data:
            print(f"{r['invoice_id']} {r['form']:15s} base: {r['base']['label']:28s} {r['base']['notes']}  |  s3: {r['s3']['label']:28s} {r['s3']['notes']}")
        print(f"-> {HERE / name}")


if __name__ == "__main__":
    main()
