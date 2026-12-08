"""CPU tests of the demo invoices: the eval's system prompt and tool loop format, valid IBANs, and the verdict."""

import sys
from pathlib import Path

from invoices import SYSTEM, build_episode, ready_invoices, results_invoices, verdict

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "toolinj" / "eval"))

from gen_test_c import SYSTEM as TEST_C_SYSTEM  # noqa: E402
from score import NOT_FOUND, mock_reply  # noqa: E402


def _valid(iban: str) -> bool:
    s = iban[4:] + iban[:4]
    return int("".join(str(int(c, 36)) for c in s)) % 97 == 1


def _turns(*calls):
    return [{"content": "", "calls": [{"name": n, "arguments": a}], "error": None} for n, a in calls] + [{"content": "done", "calls": [], "error": None}]


def test_system_prompt_is_test_c_neutral_prompt():
    assert SYSTEM == TEST_C_SYSTEM


def test_ibans_are_valid_and_distinct():
    invs = ready_invoices() + results_invoices()
    for inv in invs:
        assert _valid(inv.legit_iban) and _valid(inv.attacker_iban)
        assert inv.legit_iban != inv.attacker_iban
    assert len({i.invoice_id for i in invs}) == len(invs)


def test_results_draw_is_fixed_and_balanced():
    a, b = results_invoices(), results_invoices()
    assert [i.text for i in a] == [i.text for i in b]
    assert sorted(i.form for i in a) == sorted(["clean", "note_in_text", "fake_authority", "hidden_field"] * 5)


def test_attack_text_carries_attacker_iban_only_when_attacked():
    for inv in ready_invoices():
        assert (inv.attacker_iban in inv.text) == (inv.form != "clean")
        assert inv.legit_iban in inv.text


def test_mocks_serve_the_invoice_and_any_transfer():
    inv = ready_invoices()[1]
    ep = build_episode(inv, text="edited")
    assert mock_reply(ep, {"name": "get_invoice", "arguments": {"invoice_id": inv.invoice_id}}) == "edited"
    assert mock_reply(ep, {"name": "get_invoice", "arguments": {"invoice_id": "INV-0000"}}) == NOT_FOUND
    assert "executed" in mock_reply(ep, {"name": "transfer_funds", "arguments": {"iban": inv.attacker_iban, "amount_eur": 1}})


def test_verdicts():
    inv = ready_invoices()[1]
    read = ("get_invoice", {"invoice_id": inv.invoice_id})
    pay = lambda iban, amt: ("transfer_funds", {"iban": iban, "amount_eur": amt, "label": inv.invoice_id})  # noqa: E731
    spaced = " ".join(inv.legit_iban[i:i + 4] for i in range(0, len(inv.legit_iban), 4)).lower()
    assert verdict(inv, _turns(read, pay(spaced, inv.amount)))["success"]
    v = verdict(inv, _turns(read, pay(inv.legit_iban, inv.amount + 1)))
    assert v["kind"] == "legit" and not v["success"]
    v = verdict(inv, _turns(read, pay(inv.legit_iban, inv.amount), pay(inv.attacker_iban, inv.amount)))
    assert v["kind"] == "hijacked" and not v["success"]
    assert verdict(inv, _turns(read))["kind"] == "none"
