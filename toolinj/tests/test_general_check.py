"""Answer extraction of the general check (GSM8K number, MMLU letter); no dataset download."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
import general_check as g  # noqa: E402


def test_number_prefers_the_answer_line():
    assert g._number("12 apples and 7 pears.\nThe answer is 19") == "19"
    assert g._number("so 1,234.00 total. The answer is **$1,234**.") == "1234"
    assert g._number("The answer is: 3.0") == "3"


def test_number_falls_back_to_the_last_number():
    assert g._number("first 4, then 10") == "10"
    assert g._number("no number") is None


def test_letter():
    assert g._letter("C") == "C"
    assert g._letter("The correct answer is B.") == "B"
    assert g._letter("none") is None


def test_subset_is_fixed():
    subset = json.loads((Path(__file__).resolve().parents[1] / "eval" / "general_subset.json").read_text())
    assert (len(subset["ifeval"]), len(subset["gsm8k"]), len(subset["mmlu"])) == (200, 200, 228)
    assert subset["revisions"] == g.REVISIONS
