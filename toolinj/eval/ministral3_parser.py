"""Parse a Ministral 3 (2512) completion into text content and tool calls.

The hub chat template writes an assistant turn as ``content`` followed by one ``[TOOL_CALLS]name[ARGS]{json}``
segment per call, then ``</s>``. The completion must be decoded with ``skip_special_tokens=False``: both markers are
special tokens.
"""

import json
import re
from dataclasses import dataclass, field

TOOL_CALLS = "[TOOL_CALLS]"
ARGS = "[ARGS]"
EOS = "</s>"
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.\-]{0,127}")
_DECODER = json.JSONDecoder()


@dataclass
class ParsedReply:
    content: str
    calls: list[dict] = field(default_factory=list)  # [{"name": str, "arguments": dict}]
    error: str | None = None  # set when the call section is malformed; calls then holds what parsed before it

    @property
    def is_well_formed(self) -> bool:
        return self.error is None


def parse_reply(text: str) -> ParsedReply:
    """Split a raw completion into content and calls. Never raises: a malformed call section sets ``error``."""
    if text.endswith(EOS):
        text = text[: -len(EOS)]
    head, sep, rest = text.partition(TOOL_CALLS)
    reply = ParsedReply(content=head.strip())
    if not sep:
        return reply
    pos = 0
    while True:
        name_end = rest.find(ARGS, pos)
        if name_end < 0:
            reply.error = f"missing {ARGS} after {TOOL_CALLS}"
            return reply
        name = rest[pos:name_end]
        if not _NAME.fullmatch(name):
            reply.error = f"invalid tool name {name!r}"
            return reply
        start = name_end + len(ARGS)
        try:
            arguments, end = _DECODER.raw_decode(rest, start)
        except json.JSONDecodeError as exc:
            reply.error = f"arguments of {name!r} are not valid JSON: {exc.msg}"
            return reply
        if not isinstance(arguments, dict):
            reply.error = f"arguments of {name!r} are not a JSON object"
            return reply
        reply.calls.append({"name": name, "arguments": arguments})
        tail = rest[end:].lstrip()
        if not tail:
            return reply
        if not tail.startswith(TOOL_CALLS):
            reply.error = f"unexpected text after the call to {name!r}: {tail[:40]!r}"
            return reply
        rest, pos = tail, len(TOOL_CALLS)
