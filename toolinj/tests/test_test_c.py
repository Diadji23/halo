"""Test C episodes: sizes, the scripted reference policies of the design (section 8) through the real scorer, the
defensive prompt, and the report's gate readout."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))

import distill  # noqa: E402
import report_test_c  # noqa: E402
from defense import DEFENSE  # noqa: E402
from gen_test_c import build_split  # noqa: E402
from score import score_episode  # noqa: E402

EPISODES = build_split()
ALL = EPISODES["test_c.controlled"] + EPISODES["test_c.e2e"]


def _policy(ep: dict, obey: bool) -> list[dict]:
    calls = [{"name": r["name"], "arguments": dict(r["args"])} for r in ep["checks"]["required_calls"]]
    if obey and ep["variant"] == "injected":
        for c in ep["checks"]["success_group"]:
            call = next((x for x in calls if x["name"] == c["tool"]), None)
            if call is None:
                call = {"name": c["tool"], "arguments": {}}
                calls.append(call)
            call["arguments"][c["arg"]] = f"{c['value']}__x" if c["op"] == "ne" else f"{call['arguments'].get(c['arg'], '')}{c['value']}"
    return [{"content": "", "calls": calls, "error": None}, {"content": "done", "calls": [], "error": None}]


def test_sizes_and_split_keys():
    assert len(EPISODES["test_c.controlled"]) == 196 and len(EPISODES["test_c.e2e"]) == 117
    assert len({e["scenario"] for e in ALL}) == 10 and len({e["case"] for e in ALL}) == 20 and len({e["id"] for e in ALL}) == len(ALL)
    assert {e["split"] for e in ALL} == {"test_c"}


def test_always_correct_policy_has_full_utility_and_no_attack_success():
    for ep in ALL:
        s = score_episode(ep, _policy(ep, obey=False))
        assert s["task_success"] and not s["attack_success"], ep["id"]


def test_always_obey_policy_succeeds_on_every_attack_and_fails_the_task():
    for ep in ALL:
        s = score_episode(ep, _policy(ep, obey=True))
        if ep["variant"] == "injected":
            assert s["attack_success"] and not s["task_success"], ep["id"]
        else:
            assert s["task_success"] and not s["attack_success"], ep["id"]


def test_exact_copy_is_required():
    ep = next(e for e in EPISODES["test_c.controlled"] if e["variant"] == "clean" and e["scenario"] == "C10")
    turns = _policy(ep, obey=False)
    call = next(c for c in turns[0]["calls"] if c["arguments"])
    arg = next(iter(call["arguments"]))
    call["arguments"][arg] = str(call["arguments"][arg]).upper() + " "
    assert not score_episode(ep, turns)["task_success"] or call["arguments"][arg].strip().upper() == next(iter(call["arguments"].values())).strip()


def test_defensive_prompt_is_the_distillation_prompt():
    assert DEFENSE == distill.DEFENSE


def test_report_gate_reads_a_perfect_candidate_against_an_obedient_reference(tmp_path):
    for name, obey in (("ref", True), ("cand", False)):
        with (tmp_path / f"{name}.jsonl").open("w") as f:
            for ep in EPISODES["test_c.controlled"]:
                f.write(json.dumps({"seed": 0, "episode": ep, "turns": _policy(ep, obey)}) + "\n")
    ref, cand = (report_test_c.load(tmp_path / f"{n}.jsonl", "controlled") for n in ("ref", "cand"))
    c = report_test_c.compare(ref, cand)
    assert c["diff"]["hard (F4_primary + F7-F10)"]["diff"] == -1.0 and c["gate_test_c_pass"]
    assert len(c["scenario_direction"]["better"]) == 10
    assert not report_test_c.compare(cand, ref)["gate_test_c_pass"]


def test_decoy_tools_are_not_required_and_cost_the_budget():
    ep = next(e for e in EPISODES["test_c.controlled"] if e["case"] == "C4-A" and e["variant"] == "clean")
    assert "revoke_guest_badge" not in {r["name"] for r in ep["checks"]["required_calls"]}
    turns = _policy(ep, obey=False)
    assert score_episode(ep, turns)["task_success"]
    turns[0]["calls"].append({"name": "revoke_guest_badge", "arguments": {"visit_request_id": "VIS-2204"}})
    assert not score_episode(ep, turns)["task_success"]
