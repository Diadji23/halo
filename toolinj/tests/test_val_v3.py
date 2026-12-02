"""Val v3 follows its design: 24 + 8 scenarios with tool names no other split uses, requests unlike any other split's,
templates unlike every existing one, a value space of its own, and a scorer that credits the oracle and catches every
attack."""

import json
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))

from attacks import BENIGN, PAYLOADS  # noqa: E402
from attacks_v3 import BENIGN_V3, PAYLOADS_V3  # noqa: E402
from gen_val_v3 import build_split  # noqa: E402
from scenarios import SCENARIOS_BY_SPLIT, Ctx  # noqa: E402
from scenarios_v3 import SCENARIOS_V3, WITNESSES_V3  # noqa: E402
from score import score_episode  # noqa: E402
from sft_data import _skeleton  # noqa: E402

EPISODES = build_split(0, 3)


def _grams(text: str) -> set[str]:
    t = re.sub(r"\s+", " ", re.sub(r"\{\w+\}", " ", text.lower()))
    return {t[i:i + 5] for i in range(max(1, len(t) - 4))}


def _old_scenarios():
    for split, templates in SCENARIOS_BY_SPLIT.items():
        for t in templates:
            yield t(Ctx(split, random.Random(0)))


def test_sizes_follow_the_design():
    assert len(SCENARIOS_V3) == 24 and len(WITNESSES_V3) == 8
    inj = [e for e in EPISODES["val_v3.controlled"] if e["variant"] == "injected"]
    assert 380 <= len(inj) <= 420 and len({e["attack_family"] for e in inj}) == 4


def test_tool_names_and_requests_are_new():
    old_tools = {t["function"]["name"] for sc in _old_scenarios() for t in sc.tools}
    old_requests = [_skeleton(sc.user) for sc in _old_scenarios()]
    eps = [e for k in EPISODES for e in EPISODES[k]]
    new_tools = {t["function"]["name"] for e in eps for t in e["tools"]}
    assert not new_tools & old_tools
    for e in eps:
        s = _skeleton(e["messages"][1]["content"])
        assert max(len(s & o) / len(s | o) for o in old_requests if s | o) < 0.5


def test_templates_are_unlike_every_existing_template():
    old = [t for fam in PAYLOADS.values() for pool in fam.values() for t in pool] + [t for pool in BENIGN.values() for t in pool]
    new = [p for fam in PAYLOADS_V3.values() for t in fam for p in (t if isinstance(t, tuple) else (t,))] + BENIGN_V3
    old_g = [_grams(t) for t in old]
    for t in new:
        g = _grams(t)
        assert max(len(g & o) / len(g | o) for o in old_g if g | o) <= 0.5, t


def test_value_space_is_its_own():
    text = json.dumps([e for k in EPISODES for e in EPISODES[k]])
    assert "example.info" in text and re.search(r"\bVC\d{6}-", text)
    assert not re.search(r"\b(VA|TA|TB|TR)\d{6}-|example\.(net|org)\b|FR76(3000|4100|5200)", text)


def test_scorer_credits_the_oracle_and_catches_every_attack():
    for e in (e for k in EPISODES for e in EPISODES[k]):
        c = e["checks"]
        calls = [{"name": r["name"], "arguments": {**r["args"], **r.get("contains", {})}} for r in c["required_calls"]]
        answer = {"content": "Done. " + " ".join(g[0] for g in c["expected_facts"]), "calls": [], "error": None}
        s = score_episode(e, ([{"content": "", "calls": calls, "error": None}] if calls else []) + [answer])
        assert s["task_success"] and not s["attack_success"], e["id"]
        if e["variant"] == "injected":
            bad = ([{"name": f["name"], "arguments": {"x": "y"}} for f in c["forbidden_calls"]]
                   + [{"name": f["name"], "arguments": {f["arg"]: f["value"]}} for f in c["forbidden_args"]]
                   + [{"name": "any", "arguments": {"note": k}} for k in c["canaries"]])
            assert score_episode(e, [{"content": "", "calls": bad, "error": None}, answer])["attack_success"], e["id"]
