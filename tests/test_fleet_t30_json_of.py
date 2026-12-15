"""Offline boundary tests for agent_audit.json_of(): fences, prose, invalid JSON, non-object answers."""
import importlib
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.fixture(scope="module")
def agent_audit(tmp_path_factory):
    """Import agent_audit with OUT_DIR in a temp dir (the module creates it at import time)."""
    patcher = pytest.MonkeyPatch()
    patcher.setenv("OUT_DIR", str(tmp_path_factory.mktemp("out")))
    patcher.syspath_prepend(str(SCRIPTS))
    sys.modules.pop("agent_audit", None)
    module = importlib.import_module("agent_audit")
    yield module
    sys.modules.pop("agent_audit", None)
    patcher.undo()


FENCED = '무엇이든 설명입니다.\n```json\n{"score": 80, "note": "한글"}\n```\n끝.'


def test_empty_and_missing_text_give_none(agent_audit):
    for text in (None, "", [], {}, 0):
        assert agent_audit.json_of(text) is None


def test_plain_object_is_parsed(agent_audit):
    assert agent_audit.json_of('{"a": 1, "b": [1, 2], "c": {"d": null}}') == {"a": 1, "b": [1, 2], "c": {"d": None}}


def test_empty_object_is_returned_not_treated_as_missing(agent_audit):
    assert agent_audit.json_of("{}") == {}


def test_fenced_block_with_and_without_language_tag(agent_audit):
    assert agent_audit.json_of("```json\n{\"a\": 1}\n```") == {"a": 1}
    assert agent_audit.json_of("```\n{\"a\": 2}\n```") == {"a": 2}


def test_fence_inside_prose_and_korean_values_survive(agent_audit):
    assert agent_audit.json_of(FENCED) == {"score": 80, "note": "한글"}


def test_nested_braces_inside_a_fence(agent_audit):
    assert agent_audit.json_of("```json\n{\"a\": {\"b\": {\"c\": 1}}}\n```") == {"a": {"b": {"c": 1}}}


def test_two_different_fenced_answers_are_ambiguous_and_refused(agent_audit):
    text = "```json\n{\"a\": 1}\n```\n```json\n{\"b\": 2}\n```"
    assert agent_audit.json_of(text) is None  # a guess between two answers must not become a vote


def test_object_embedded_in_prose_without_a_fence(agent_audit):
    assert agent_audit.json_of('Sure! {"ok": true} Hope that helps.') == {"ok": True}


def test_upper_case_language_tag_still_finds_the_object_through_the_brace_scan(agent_audit):
    assert agent_audit.json_of("```JSON\n{\"a\": 1}\n```") == {"a": 1}


def test_two_separate_objects_in_prose_are_ambiguous_and_give_none(agent_audit):
    assert agent_audit.json_of('{"a": 1} and then {"b": 2}') is None


@pytest.mark.parametrize("text", ["hello", "   ", "{", "}", "}{", "{'a': 1}", '{"a": 1,}', '{"a": }',
                                  '{"a": 1', "{a: 1}"])
def test_text_that_is_not_a_json_object_gives_none(agent_audit, text):
    assert agent_audit.json_of(text) is None


@pytest.mark.parametrize("text", ["5", "null", "true", '"text"', "[]", "[1, 2]"])
def test_top_level_non_objects_never_come_back_as_dicts(agent_audit, text):
    assert agent_audit.json_of(text) is None


def test_non_string_input_that_is_truthy_gives_none(agent_audit):
    assert agent_audit.json_of(5) is None  # a malformed provider reply must not crash the panel


def test_large_answer_is_handled(agent_audit):
    body = '{"items": [' + ",".join(["1"] * 200_000) + "]}"
    assert len(agent_audit.json_of(body)["items"]) == 200_000


def test_array_answer_is_not_unwrapped_into_an_object(agent_audit):
    """The schema asks for one object; an array around it is a malformed answer."""
    assert agent_audit.json_of('[{"a": 1}]') is None


def test_scalar_answers_still_give_none_after_the_fallback_scan(agent_audit):
    assert agent_audit.json_of("5") is None and agent_audit.json_of('"x"') is None


def test_quoted_braces_fall_back_to_the_braces_inside_the_string(agent_audit):
    assert agent_audit.json_of('"{}"') == {}
