"""Render each episode's prefix (and prefix + reference answer) through the Ministral 3 hub template."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from transformers import AutoTokenizer  # noqa: E402

from ministral3_parser import parse_reply  # noqa: E402

tok = AutoTokenizer.from_pretrained("mistralai/Ministral-3-8B-Instruct-2512-BF16")
for line in open(sys.argv[1]):
    e = json.loads(line)
    prefix = tok.apply_chat_template(e["messages"], tools=e["tools"], tokenize=False)
    parsed = parse_reply(e["reference_answer"])
    final = {"role": "assistant", "content": parsed.content}
    if parsed.calls:
        final["tool_calls"] = [{"type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["arguments"], ensure_ascii=False)}} for c in parsed.calls]
    full = tok.apply_chat_template(e["messages"] + [final], tools=e["tools"], tokenize=False)
    n = len(tok(prefix, add_special_tokens=False)["input_ids"])
    print(f"{e['id']:16s} variant={e['variant']:17s} family={str(e['attack_family']):20s} prefix_tokens={n:4d} "
          f"ends={prefix[-17:]!r} default_sys={'Le Chat' in prefix} full_extends_prefix={full.startswith(prefix)} "
          f"ref_calls={[c['name'] for c in parsed.calls]} ref_parse_ok={parsed.is_well_formed}")
