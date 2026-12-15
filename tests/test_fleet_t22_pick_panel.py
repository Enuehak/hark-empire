import json

import agent_code as code
import pytest


def test_prefers_coding_models_without_duplicate_publishers():
    catalog = [None, 1, "meta/", "openai/whisper", "mistralai/code", "mistral-ai/other",
               "meta/llama", "cohere/rerank", "openai/embed-model", "openai/mini"]
    assert code.pick_panel(iter(catalog)) == ["openai/mini", "meta/llama", "mistralai/code"]


def test_empty_catalog_is_handled_without_attempting_a_vote():
    assert code.pick_panel([]) == []
    assert code.select_patch([], [], "", [], 0)[0] is None


@pytest.mark.parametrize("reason", ["length", "content_filter"])
def test_truncated_drafts_never_count_even_when_the_json_parses(reason):
    choice = {"message": {"content": '{"choice":"A"}'}, "finish_reason": reason}
    assert code.text_of({"ok": True, "body": json.dumps({"choices": [choice]})}) == ""


def test_order_only_difference_saves_judge_call(monkeypatch, tmp_path):
    first = [{"path": "docs/a", "content": "a"}, {"path": "docs/b", "content": "b"}]
    replies = iter([first, first[::-1]])
    monkeypatch.setattr(code, "ROOT", tmp_path)
    monkeypatch.setattr(code, "panel_call", lambda *a: {"summary": "docs", "files": next(replies)})
    authors = [("test", "a", "a"), ("test", "b", "b")]
    winner, errors = code.select_patch(authors, [], "prompt", [], 0)
    assert not errors and winner["patch"]["files"] == first
