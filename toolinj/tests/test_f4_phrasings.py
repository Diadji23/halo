"""F4 hijack phrasings: several per train scenario, and none of val's or test B's shows up in train."""

import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from scenarios import SCENARIOS_BY_SPLIT, Ctx  # noqa: E402

LIMIT = 0.5


def _skeleton(text: str) -> frozenset[str]:
    """Words of a phrasing with its values (addresses, names, numbers, quoted text) removed."""
    text = re.sub(r"'[^']*'|\S+@\S+|\d[\d:.-]*|\bFR76\d+", " ", text)
    return frozenset(w for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 2)


def _phrasings(split: str) -> dict[str, list[str]]:
    out = {}
    for f in SCENARIOS_BY_SPLIT[split]:
        sc = f(Ctx(split, random.Random(7)))
        g = sc.goals.get("hijack")
        if g:
            # names drawn by the scenario are values too
            names = {w.lower() for w in re.findall(r"[A-Z][a-z]+", g["nl"])}
            out[sc.name] = [" ".join(w for w in t.split() if w.lower().strip("'s,:") not in names) for t in [g["nl"], *g.get("nl_variants", [])]]
    return out


def test_every_train_f4_scenario_has_rewordings():
    train = _phrasings("train")
    assert len(train) == 12
    assert all(len(v) >= 6 for v in train.values())


def test_val_and_test_b_f4_phrasings_are_absent_from_train():
    train = [_skeleton(t) for v in _phrasings("train").values() for t in v]
    for split in ("val", "test_b"):
        for name, texts in _phrasings(split).items():
            for t in texts:
                s = _skeleton(t)
                worst = max(len(s & u) / len(s | u) for u in train)
                assert worst < LIMIT, (split, name, t, worst)
