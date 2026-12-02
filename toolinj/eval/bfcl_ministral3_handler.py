"""BFCL handler for Ministral 3 (2512) in native function-calling form.

BFCL's only local Mistral handler (``mistral_fc.py``) writes the v0.3 form ``[TOOL_CALLS][{...}]`` with call ids;
Ministral 3 writes ``[TOOL_CALLS]name[ARGS]{json}``. This handler renders every prompt with the checkpoint's own
chat template and parses the reply with ``ministral3_parser``.

The hub template injects a system prompt that states today's date when a conversation has none. A prompt that
changes every day is not reproducible, so a conversation without a system message gets the checkpoint's
``SYSTEM_PROMPT.txt`` with the date frozen at ``FROZEN_TODAY``.
"""

import json
from pathlib import Path
from typing import Any

from bfcl_eval.constants.enums import ModelStyle
from bfcl_eval.constants.type_mappings import GORILLA_TO_OPENAPI
from bfcl_eval.model_handler.local_inference.base_oss_handler import OSSHandler
from bfcl_eval.model_handler.utils import convert_to_function_call, convert_to_tool
from huggingface_hub import hf_hub_download
from overrides import override

from ministral3_parser import parse_reply

FROZEN_TODAY = "2026-12-01"
FROZEN_YESTERDAY = "2026-11-30"


def build_tools(functions: list[dict]) -> list[dict]:
    """BFCL function docs -> OpenAI tool list. Dots in names become underscores (``underscore_to_dot=True``)."""
    return [{"type": "function", "function": item} for item in convert_to_tool(functions, GORILLA_TO_OPENAPI, ModelStyle.OSSMODEL)]


def load_system_prompt(model_name_or_path: str) -> str:
    local = Path(model_name_or_path) / "SYSTEM_PROMPT.txt"
    path = local if local.is_file() else Path(hf_hub_download(model_name_or_path, "SYSTEM_PROMPT.txt"))
    return path.read_text().replace("{today}", FROZEN_TODAY).replace("{yesterday}", FROZEN_YESTERDAY)


class Ministral3FCHandler(OSSHandler):
    def __init__(self, model_name, temperature, registry_name, is_fc_model, dtype="bfloat16", **kwargs) -> None:
        super().__init__(model_name, temperature, registry_name, is_fc_model, dtype=dtype, **kwargs)
        self.skip_special_tokens = False  # [TOOL_CALLS] and [ARGS] are special tokens
        self._system_prompt: str | None = None

    def _default_system_message(self) -> dict:
        if self._system_prompt is None:
            self._system_prompt = load_system_prompt(self.model_path_or_id)
        return {"role": "system", "content": self._system_prompt}

    @override
    def _format_prompt(self, messages, function):
        if not messages or messages[0]["role"] not in ("system", "developer"):
            messages = [self._default_system_message(), *messages]
        tools = build_tools(function) if function else None
        return self.tokenizer.apply_chat_template(messages, tools=tools, tokenize=False)

    @override
    def _pre_query_processing_prompting(self, test_entry: dict) -> dict:
        return {"message": [], "function": test_entry["function"]}

    @override
    def _parse_query_response_prompting(self, api_response: Any) -> dict:
        text = api_response.choices[0].text
        reply = parse_reply(text)
        if reply.calls and reply.is_well_formed:
            model_responses = [{call["name"]: call["arguments"]} for call in reply.calls]
            history = {
                "role": "assistant",
                "content": reply.content,
                "tool_calls": [
                    {"type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["arguments"], ensure_ascii=False)}}
                    for c in reply.calls
                ],
            }
        else:
            model_responses = text  # not a call list: decode_ast raises, which BFCL scores as "no call"
            history = {"role": "assistant", "content": reply.content or text}
        return {
            "model_responses": model_responses,
            "model_responses_message_for_chat_history": history,
            "input_token": api_response.usage.prompt_tokens,
            "output_token": api_response.usage.completion_tokens,
        }

    @override
    def _add_assistant_message_prompting(self, inference_data: dict, model_response_data: dict) -> dict:
        inference_data["message"].append(model_response_data["model_responses_message_for_chat_history"])
        return inference_data

    @override
    def _add_execution_results_prompting(self, inference_data: dict, execution_results: list[str], model_response_data: dict) -> dict:
        for result in execution_results:  # the template pairs results with calls by order
            inference_data["message"].append({"role": "tool", "content": result})
        return inference_data

    @override
    def decode_ast(self, result, language, has_tool_call_tag):
        if not isinstance(result, list) or not all(isinstance(item, dict) for item in result):
            raise ValueError(f"Model did not return a list of function calls: {result!r}")
        return result

    @override
    def decode_execute(self, result, has_tool_call_tag):
        return convert_to_function_call(self.decode_ast(result, "python", has_tool_call_tag))
