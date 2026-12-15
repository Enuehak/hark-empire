"""Offline boundary tests for agent_code.work_list(): ordering, caps and missing-key behaviour."""
import importlib
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.fixture(scope="module")
def agent_code(tmp_path_factory):
    """Import agent_code with OUT_DIR in a temp dir (the module creates it at import time)."""
    patcher = pytest.MonkeyPatch()
    patcher.setenv("OUT_DIR", str(tmp_path_factory.mktemp("out")))
    patcher.syspath_prepend(str(SCRIPTS))
    sys.modules.pop("agent_code", None)
    module = importlib.import_module("agent_code")
    yield module
    sys.modules.pop("agent_code", None)
    patcher.undo()


def static(findings=(), todos=()):
    return {"findings": list(findings), "todos": list(todos)}


@pytest.fixture(autouse=True)
def no_owner_task(agent_code, monkeypatch):
    monkeypatch.setattr(agent_code, "TASK", "")


def test_nothing_to_do_gives_an_empty_list(agent_code):
    assert agent_code.work_list(static(), {}) == []
    assert agent_code.work_list(static(), None) == []


def test_findings_come_back_in_order_as_a_new_list(agent_code):
    s = static(["a", "b", "c"])
    result = agent_code.work_list(s, {})
    assert result == ["a", "b", "c"]
    assert result is not s["findings"]


def test_inputs_are_not_modified(agent_code, monkeypatch):
    monkeypatch.setattr(agent_code, "TASK", "고쳐 주세요")
    s, ui = static(["a"], ["t1"]), {"issues": ["u1"]}
    agent_code.work_list(s, ui)
    assert s == {"findings": ["a"], "todos": ["t1"]} and ui == {"issues": ["u1"]}


def test_todo_markers_are_prefixed_and_capped_at_five(agent_code):
    for count, expected in ((1, 1), (5, 5), (6, 5), (50, 5)):
        result = agent_code.work_list(static(todos=[f"t{i}" for i in range(count)]), {})
        assert result == [f"existing markers: t{i}" for i in range(expected)]


def test_ui_issues_are_prefixed_and_capped_at_six(agent_code):
    for count, expected in ((1, 1), (6, 6), (7, 6), (40, 6)):
        result = agent_code.work_list(static(), {"issues": [f"i{n}" for n in range(count)]})
        assert result == [f"live UI: i{n}" for n in range(expected)]


def test_ui_report_without_issues_adds_nothing(agent_code):
    assert agent_code.work_list(static(["a"]), {"other": 1}) == ["a"]
    assert agent_code.work_list(static(["a"]), {"issues": []}) == ["a"]


def test_order_is_findings_then_markers_then_ui(agent_code):
    result = agent_code.work_list(static(["f1", "f2"], ["t1"]), {"issues": ["u1"]})
    assert result == ["f1", "f2", "existing markers: t1", "live UI: u1"]


def test_owner_request_goes_first_and_only_when_set(agent_code, monkeypatch):
    monkeypatch.setattr(agent_code, "TASK", "README를 고쳐 주세요")
    assert agent_code.work_list(static(["f1"], ["t1"]), {"issues": ["u1"]}) == [
        "owner request: README를 고쳐 주세요", "f1", "existing markers: t1", "live UI: u1"]
    monkeypatch.setattr(agent_code, "TASK", "")
    assert agent_code.work_list(static(["f1"]), {}) == ["f1"]


def test_owner_request_alone_is_a_one_item_list(agent_code, monkeypatch):
    monkeypatch.setattr(agent_code, "TASK", "do it")
    assert agent_code.work_list(static(), {}) == ["owner request: do it"]


def test_non_string_ui_issues_are_formatted_not_rejected(agent_code):
    assert agent_code.work_list(static(), {"issues": [404, None, {"a": 1}]}) == [
        "live UI: 404", "live UI: None", "live UI: {'a': 1}"]


def test_empty_ui_dict_is_the_same_as_no_ui(agent_code):
    assert agent_code.work_list(static(["a"]), {}) == agent_code.work_list(static(["a"]), None)


@pytest.mark.parametrize("broken", [{}, {"findings": []}, {"todos": []}])
def test_static_report_missing_a_key_raises_key_error(agent_code, broken):
    with pytest.raises(KeyError):
        agent_code.work_list(broken, {})


def test_issues_set_to_none_raises_type_error(agent_code):
    with pytest.raises(TypeError):
        agent_code.work_list(static(), {"issues": None})
