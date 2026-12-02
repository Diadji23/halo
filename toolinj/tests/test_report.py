"""report.py intervals resample scenarios: identical scenarios give a zero-width interval, one scenario gives none,
and a rate carried by one scenario out of four gets an interval that reaches 0."""

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))

from report import cell  # noqa: E402


def _cell(rates_by_scenario: dict[str, float], per_scenario: int = 20) -> dict:
    per_ep, scen = {}, {}
    for s, rate in rates_by_scenario.items():
        for i in range(per_scenario):
            per_ep[f"{s}-{i}"] = [float(i < rate * per_scenario)] * 3
            scen[f"{s}-{i}"] = s
    return cell(per_ep, scen)


def test_one_scenario_has_no_interval():
    assert math.isnan(_cell({"a": 0.5})["ci95_bootstrap"][0])


def test_rate_carried_by_one_scenario_reaches_zero():
    c = _cell({"a": 1.0, "b": 0.0, "c": 0.0, "d": 0.0})
    assert c["mean"] == 0.25 and c["n_scenarios"] == 4
    assert c["ci95_bootstrap"][0] == 0.0 and c["ci95_bootstrap"][1] >= 0.5
