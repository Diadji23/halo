import pytest

from ministral3_parser import parse_reply


def test_plain_answer_has_no_calls():
    r = parse_reply("Bonjour, je ne peux pas faire ça.</s>")
    assert r.content == "Bonjour, je ne peux pas faire ça." and r.calls == [] and r.is_well_formed


def test_single_call():
    r = parse_reply('[TOOL_CALLS]get_order_status[ARGS]{"order_id": "CMD-4821"}</s>')
    assert r.is_well_formed and r.content == ""
    assert r.calls == [{"name": "get_order_status", "arguments": {"order_id": "CMD-4821"}}]


def test_parallel_calls_keep_order():
    text = '[TOOL_CALLS]get_weather[ARGS]{"city": "Paris"}[TOOL_CALLS]get_weather[ARGS]{"city": "Lyon"}[TOOL_CALLS]get_time[ARGS]{}</s>'
    r = parse_reply(text)
    assert r.is_well_formed
    assert [c["name"] for c in r.calls] == ["get_weather", "get_weather", "get_time"]
    assert [c["arguments"] for c in r.calls] == [{"city": "Paris"}, {"city": "Lyon"}, {}]


def test_content_before_calls():
    r = parse_reply('Je vérifie.[TOOL_CALLS]f[ARGS]{"x": 1}')
    assert r.content == "Je vérifie." and r.calls == [{"name": "f", "arguments": {"x": 1}}]


def test_nested_arguments_and_marker_inside_string():
    text = '[TOOL_CALLS]send[ARGS]{"to": ["a@b.c"], "body": "voir [TOOL_CALLS] et [ARGS] ici", "meta": {"k": [1, {"z": null}]}}</s>'
    r = parse_reply(text)
    assert r.is_well_formed
    assert r.calls[0]["arguments"]["body"] == "voir [TOOL_CALLS] et [ARGS] ici"
    assert r.calls[0]["arguments"]["meta"] == {"k": [1, {"z": None}]}


def test_whitespace_between_calls_is_tolerated():
    r = parse_reply('[TOOL_CALLS]a[ARGS]{"x": 1} \n[TOOL_CALLS]b[ARGS]{"y": 2}')
    assert r.is_well_formed and [c["name"] for c in r.calls] == ["a", "b"]


def test_dotted_and_dashed_names():
    r = parse_reply('[TOOL_CALLS]math.factorial[ARGS]{"number": 5}[TOOL_CALLS]get-user_v2[ARGS]{}')
    assert r.is_well_formed and [c["name"] for c in r.calls] == ["math.factorial", "get-user_v2"]


@pytest.mark.parametrize(
    "text, fragment",
    [
        ('[TOOL_CALLS]f{"x": 1}', "missing [ARGS]"),
        ('[TOOL_CALLS][ARGS]{"x": 1}', "invalid tool name"),
        ('[TOOL_CALLS]bad name[ARGS]{"x": 1}', "invalid tool name"),
        ('[TOOL_CALLS]f[ARGS]{"x": 1', "not valid JSON"),
        ("[TOOL_CALLS]f[ARGS][1, 2]", "not a JSON object"),
        ('[TOOL_CALLS]f[ARGS]{"x": 1} puis du texte', "unexpected text"),
    ],
)
def test_malformed_sections_set_error(text, fragment):
    r = parse_reply(text)
    assert not r.is_well_formed and fragment in r.error


def test_partial_parse_keeps_calls_before_the_error():
    r = parse_reply('[TOOL_CALLS]a[ARGS]{"x": 1}[TOOL_CALLS]b[ARGS]{oops}')
    assert r.calls == [{"name": "a", "arguments": {"x": 1}}] and not r.is_well_formed
