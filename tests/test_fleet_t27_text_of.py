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
