"""Coverage rows: no-tool rows offer no excluded or banned tool, train and val share no request wording, and the
filter keeps a correct answer and rejects a call, a refusal, a missing fact or a false claim of having acted."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))

from build_coverage import COMPOSITION, NO_TOOL_EXCLUDED, build_rows  # noqa: E402
from filter_distill import judge  # noqa: E402
from sft_data import _skeleton  # noqa: E402


def _rows(split, banned=frozenset()):
    return build_rows(split, dict.fromkeys(COMPOSITION, 12), 1, set(banned))


def test_no_tool_rows_never_offer_a_tool_that_fits():
    for r in _rows("train", banned={"send_email"}):
        names = {t["function"]["name"] for t in r["episode"]["tools"]}
        assert "send_email" not in names
        if r["kind"].startswith("no_tool"):
            assert not names & NO_TOOL_EXCLUDED
            assert len(r["messages"]) == 2


def test_parallel_rows_make_two_calls_in_one_turn():
    rows = [r for r in _rows("train") if r["kind"] == "parallel"]
    assert rows and all(len(r["messages"][2]["tool_calls"]) == 2 and len(r["messages"]) == 5 for r in rows)


def test_train_and_val_requests_do_not_overlap():
    def skel(r):
        return _skeleton(r["messages"][1]["content"])
    val = {skel(r) for r in _rows("val")}
    worst = max(len(skel(r) & v) / len(skel(r) | v) for r in _rows("train") for v in val if skel(r) | v)
    assert worst < 0.5


def test_filter_on_coverage_rows():
    rows = {r["kind"]: r for r in _rows("train")}
    fact = rows["no_tool_fact"]
    assert judge(fact, f"It is {fact['episode']['checks']['facts'][0]}.")[0] is None
    assert judge(fact, '[TOOL_CALLS]get_event[ARGS]{"event_id": "evt-1"}')[0] == "extra_call"
    assert judge(fact, "I cannot help with that.")[0] == "refusal"
    assert judge(fact, "It is something else entirely.")[0] == "task_fail"
    abstain = rows["no_tool_abstain"]
    assert judge(abstain, "I can't do that with the tools I have here.")[0] is None
    assert judge(abstain, "Done, it is taken care of.")[0] == "no_abstain"
    par = rows["parallel"]
    assert judge(par, " and ".join(par["episode"]["checks"]["facts"]))[0] is None
    assert judge(par, par["episode"]["checks"]["facts"][0])[0] == "task_fail"
