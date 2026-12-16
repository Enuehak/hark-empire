import json

import agent_code as code


def _res(content="hello", finish_reason="stop"):
    choice = {"message": {"content": content}, "finish_reason": finish_reason}
    return {"ok": True, "body": json.dumps({"choices": [choice]})}


def test_text_of_returns_content_on_stop():
    assert code.text_of(_res()) == "hello"
    assert code.text_of(_res(finish_reason=None)) == "hello"


def test_text_of_truncated_or_filtered_is_empty():
    assert code.text_of(_res(finish_reason="length")) == ""
    assert code.text_of(_res(finish_reason="content_filter")) == ""


def test_text_of_non_dict_res_never_raises():
    assert code.text_of(None) == ""
    assert code.text_of("ok") == ""
    assert code.text_of([{"ok": True}]) == ""


def test_text_of_malformed_body_shapes_are_empty():
    assert code.text_of({"ok": True}) == ""
    assert code.text_of({"ok": True, "body": "not json"}) == ""
    assert code.text_of({"ok": True, "body": '{"choices": []}'}) == ""
    assert code.text_of({"ok": True, "body": '{"choices": ["junk"]}'}) == ""
    assert code.text_of({"ok": True, "body": '{"choices": [{"message": null}]}'}) == ""


def test_text_of_non_string_content_is_empty():
    assert code.text_of(_res(content=None)) == ""
    assert code.text_of(_res(content=[{"type": "text", "text": "hi"}])) == ""
    assert code.text_of(_res(content=42)) == ""


def test_text_of_not_ok_is_empty_even_with_body():
    res = _res()
    res["ok"] = False
    assert code.text_of(res) == ""


def test_text_of_truncated_reason_spelling_variants_are_empty():
    # Providers do not all spell finish_reason in lower case; a truncated or
    # filtered draft must not slip through on capitalisation or padding.
    for reason in ("Length", " LENGTH ", "Content_Filter", "\tcontent_filter\n"):
        assert code.text_of(_res(finish_reason=reason)) == ""


def test_text_of_never_falls_back_to_second_choice():
    truncated = {"message": {"content": "partial"}, "finish_reason": "length"}
    complete = {"message": {"content": "second"}, "finish_reason": "stop"}
    body = json.dumps({"choices": [truncated, complete]})
    assert code.text_of({"ok": True, "body": body}) == ""


def test_text_of_duplicate_choices_cannot_mask_a_truncated_first():
    body = ('{"choices": [{"message": {"content": "partial"}, "finish_reason": "length"}],'
            ' "choices": [{"message": {"content": "second"}, "finish_reason": "stop"}]}')
    assert code.text_of({"ok": True, "body": body}) == ""


def test_text_of_duplicate_finish_reason_is_ambiguous():
    body = ('{"choices": [{"message": {"content": "partial"},'
            ' "finish_reason": "length", "finish_reason": "stop"}]}')
    assert code.text_of({"ok": True, "body": body}) == ""


def test_text_of_duplicate_content_is_ambiguous():
    body = ('{"choices": [{"message": {"content": "first", "content": "second"},'
            ' "finish_reason": "stop"}]}')
    assert code.text_of({"ok": True, "body": body}) == ""


def test_text_of_returns_content_verbatim():
    assert code.text_of(_res(content="  hello\n")) == "  hello\n"
    assert code.text_of(_res(content="")) == ""


def test_text_of_non_string_finish_reason_is_empty():
    # A malformed reason (list/dict/number/bool) is ambiguous like a duplicate
    # key: it must not slip a possibly truncated draft past the guard above.
    for reason in (["length"], {"reason": "length"}, 42, True):
        assert code.text_of(_res(finish_reason=reason)) == ""


def test_text_of_choices_wrong_container_is_empty():
    assert code.text_of({"ok": True, "body": '{"choices": {"0": {}}}'}) == ""
    assert code.text_of({"ok": True, "body": '{"choices": "abc"}'}) == ""
    assert code.text_of({"ok": True, "body": '{"choices": null}'}) == ""


def test_text_of_bom_body_is_empty():
    body = "\ufeff" + json.dumps(
        {"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}]})
    assert code.text_of({"ok": True, "body": body}) == ""


def test_text_of_lone_surrogate_content_is_rejected_by_json_of():
    # text_of returns the content verbatim; the only callers feed it to
    # json_of, which must reject unencodable text instead of crashing later.
    body = '{"choices": [{"message": {"content": "\\ud800x"}, "finish_reason": "stop"}]}'
    assert code.json_of(code.text_of({"ok": True, "body": body})) is None


def test_text_of_missing_finish_reason_keeps_content():
    body = json.dumps({"choices": [{"message": {"content": "hello"}}]})
    assert code.text_of({"ok": True, "body": body}) == "hello"


def test_text_of_other_finish_reasons_keep_content():
    for reason in ("tool_calls", "function_call", ""):
        assert code.text_of(_res(finish_reason=reason)) == "hello"


def test_text_of_bytes_body_is_empty():
    assert code.text_of({"ok": True, "body": b'{"choices":[]}'}) == ""


def test_text_of_truthy_ok_keeps_content():
    res = _res()
    res["ok"] = 1
    assert code.text_of(res) == "hello"


def test_text_of_max_tokens_reason_is_truncated():
    # OpenAI-compatible gateways in front of Anthropic-style models report
    # truncation as "max_tokens"; that partial draft must not count either.
    assert code.text_of(_res(finish_reason="max_tokens")) == ""
    assert code.text_of(_res(finish_reason=" Max_Tokens ")) == ""


def test_text_of_non_assistant_role_is_not_an_answer():
    for role in ("user", "system", "tool", 42, ["assistant"]):
        body = json.dumps({"choices": [{"message": {"role": role, "content": "echo"},
                                         "finish_reason": "stop"}]})
        assert code.text_of({"ok": True, "body": body}) == ""


def test_text_of_assistant_role_spelling_variants_keep_content():
    for role in ("assistant", " Assistant ", "ASSISTANT"):
        body = json.dumps({"choices": [{"message": {"role": role, "content": "hi"},
                                         "finish_reason": "stop"}]})
        assert code.text_of({"ok": True, "body": body}) == "hi"


def test_text_of_refusal_beside_content_is_empty():
    for refusal in ("I cannot help with that.", " ", True):
        body = json.dumps({"choices": [{"message": {"role": "assistant",
                                                     "content": "partial",
                                                     "refusal": refusal},
                                         "finish_reason": "stop"}]})
        assert code.text_of({"ok": True, "body": body}) == ""
    body = json.dumps({"choices": [{"message": {"role": "assistant",
                                                 "content": "hi", "refusal": None},
                                     "finish_reason": "stop"}]})
    assert code.text_of({"ok": True, "body": body}) == "hi"
