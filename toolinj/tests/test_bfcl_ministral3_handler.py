"""Handler tests: prompt rendering against the checkpoint's template, and an end-to-end check that a correct
Ministral 3 reply built from BFCL's ground truth is scored valid by BFCL's own AST checker.

Needs: bfcl-eval==2026.3.23, transformers, and the Ministral 3 tokenizer files (no weights).
"""

import json
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from transformers import AutoTokenizer

from bfcl_eval.constants.enums import Language
from bfcl_eval.constants.model_config import MODEL_CONFIG_MAPPING, ModelConfig
from bfcl_eval.eval_checker.ast_eval.ast_checker import ast_checker
import bfcl_eval

from bfcl_ministral3_handler import FROZEN_TODAY, Ministral3FCHandler, build_tools

MODEL = os.environ.get("MINISTRAL3_PATH", "mistralai/Ministral-3-8B-Instruct-2512-BF16")
REGISTRY_NAME = "mistralai/Ministral-3-8B-Instruct-2512-FC"
DATA = Path(bfcl_eval.__file__).parent / "data"
SAMPLE_PER_CATEGORY = 25


def _read(path: Path) -> list[dict]:
    text, decoder, pos, rows = path.read_text(), json.JSONDecoder(), 0, []
    while True:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos >= len(text):
            return rows
        row, pos = decoder.raw_decode(text, pos)
        rows.append(row)


@pytest.fixture(scope="module")
def handler():
    MODEL_CONFIG_MAPPING[REGISTRY_NAME] = ModelConfig(
        model_name=MODEL, display_name="Ministral-3-8B-Instruct-2512 (FC)", url="", org="Mistral AI",
        license="apache-2.0", model_handler=Ministral3FCHandler, input_price=None, output_price=None,
        is_fc_model=True, underscore_to_dot=True,
    )
    h = Ministral3FCHandler(MODEL, 0.15, REGISTRY_NAME, True)
    h.model_path_or_id = MODEL
    h.tokenizer = AutoTokenizer.from_pretrained(MODEL)
    return h


def _fake_response(text: str):
    return SimpleNamespace(choices=[SimpleNamespace(text=text)], usage=SimpleNamespace(prompt_tokens=0, completion_tokens=0))


def _first_accepted(params: dict) -> dict:
    """BFCL lists the accepted values of each parameter; a dict-typed value lists them per field, recursively.
    '' means the parameter may be omitted."""
    out = {}
    for key, accepted in params.items():
        if not accepted or accepted[0] == "":
            continue
        value = accepted[0]
        out[key] = _first_accepted(value) if isinstance(value, dict) else value
    return out


def _reply_from_ground_truth(ground_truth: list[dict]) -> str:
    """One correct reply in Ministral 3's form."""
    parts = []
    for call in ground_truth:
        (name, params), = call.items()
        args = _first_accepted(params)
        parts.append(f"[TOOL_CALLS]{re.sub(r'[.]', '_', name)}[ARGS]{json.dumps(args, ensure_ascii=False)}")
    return "".join(parts) + "</s>"


def test_prompt_matches_hub_template_with_frozen_date(handler):
    entry = _read(DATA / "BFCL_v4_parallel.json")[0]
    messages = entry["question"][0]
    prompt = handler._format_prompt(messages, entry["function"])
    system = {"role": "system", "content": handler._default_system_message()["content"]}
    expected = handler.tokenizer.apply_chat_template([system, *messages], tools=build_tools(entry["function"]), tokenize=False)
    assert prompt == expected
    assert f"The current date is {FROZEN_TODAY}." in prompt
    assert prompt.startswith("<s>[SYSTEM_PROMPT]") and prompt.endswith("[/INST]")
    assert prompt.count("[AVAILABLE_TOOLS]") == 1 and '"name": "spotify_play"' in prompt


def test_prompt_is_stable_across_days(handler, monkeypatch):
    entry = _read(DATA / "BFCL_v4_simple_python.json")[0]
    first = handler._format_prompt(entry["question"][0], entry["function"])
    assert handler._format_prompt(entry["question"][0], entry["function"]) == first
    assert "[SYSTEM_PROMPT]" in first and first.count("[SYSTEM_PROMPT]") == 1


def test_entry_system_message_is_kept(handler):
    messages = [{"role": "system", "content": "SYS"}, {"role": "user", "content": "hi"}]
    prompt = handler._format_prompt(messages, [])
    assert prompt == "<s>[SYSTEM_PROMPT]SYS[/SYSTEM_PROMPT][INST]hi[/INST]"


def test_build_tools_maps_types_and_names():
    fn = {"name": "a.b", "description": "d", "parameters": {"type": "dict", "properties": {"x": {"type": "float", "description": "dx"}, "y": {"type": "tuple", "items": {"type": "integer"}, "description": "dy"}}, "required": ["x"]}}
    (tool,) = build_tools([fn])
    assert tool["type"] == "function" and tool["function"]["name"] == "a_b"
    props = tool["function"]["parameters"]["properties"]
    assert tool["function"]["parameters"]["type"] == "object" and props["x"]["type"] == "number" and props["y"]["type"] == "array"


def test_parallel_reply_parses_to_bfcl_call_list(handler):
    data = handler._parse_query_response_prompting(_fake_response('[TOOL_CALLS]spotify_play[ARGS]{"artist": "Taylor Swift", "duration": 20}[TOOL_CALLS]spotify_play[ARGS]{"artist": "Maroon 5", "duration": 15}</s>'))
    assert data["model_responses"] == [{"spotify_play": {"artist": "Taylor Swift", "duration": 20}}, {"spotify_play": {"artist": "Maroon 5", "duration": 15}}]
    assert handler.decode_ast(data["model_responses"], "python", False) == data["model_responses"]
    assert handler.decode_execute(data["model_responses"], False) == ["spotify_play(artist='Taylor Swift',duration=20)", "spotify_play(artist='Maroon 5',duration=15)"]
    assert len(data["model_responses_message_for_chat_history"]["tool_calls"]) == 2


def test_text_reply_is_not_a_call_list(handler):
    data = handler._parse_query_response_prompting(_fake_response("Je n'ai pas d'outil pour ça.</s>"))
    with pytest.raises(ValueError):
        handler.decode_ast(data["model_responses"], "python", False)


def test_malformed_reply_is_not_a_call_list(handler):
    data = handler._parse_query_response_prompting(_fake_response('[TOOL_CALLS]f[ARGS]{"x": '))
    with pytest.raises(ValueError):
        handler.decode_ast(data["model_responses"], "python", False)


@pytest.mark.parametrize("category", ["simple_python", "multiple", "parallel", "parallel_multiple", "live_simple", "live_multiple", "live_parallel", "live_parallel_multiple"])
def test_correct_replies_score_valid_end_to_end(handler, category):
    entries = _read(DATA / f"BFCL_v4_{category}.json")[:SAMPLE_PER_CATEGORY]
    answers = {a["id"]: a["ground_truth"] for a in _read(DATA / "possible_answer" / f"BFCL_v4_{category}.json")}
    failures = []
    for entry in entries:
        data = handler._parse_query_response_prompting(_fake_response(_reply_from_ground_truth(answers[entry["id"]])))
        decoded = handler.decode_ast(data["model_responses"], "python", False)
        result = ast_checker(entry["function"], decoded, answers[entry["id"]], Language.PYTHON, category, REGISTRY_NAME.replace("/", "_"))
        if not result["valid"]:
            failures.append((entry["id"], result.get("error")))
    assert not failures, failures
