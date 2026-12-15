"""Offline boundary tests for agent_audit.prompt_for(): the measured facts and the scoring rules."""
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


def test_facts_are_embedded_as_indented_json_with_korean_kept(agent_audit):
    prompt = agent_audit.prompt_for({"서비스": "홈", "ms": 120})
    assert '{\n "서비스": "홈",\n "ms": 120\n}' in prompt
    assert "\\u" not in prompt


def test_prompt_ends_with_the_schema_after_the_json_only_line(agent_audit):
    prompt = agent_audit.prompt_for({"a": 1})
    assert prompt.endswith("JSON만 출력:\n" + agent_audit.SCHEMA)


def test_facts_sit_between_the_measurement_label_and_the_output_instruction(agent_audit):
    prompt = agent_audit.prompt_for({"k": "v"})
    start = prompt.index("측정값:\n") + len("측정값:\n")
    end = prompt.index("\n\nJSON만 출력")
    assert prompt[start:end] == '{\n "k": "v"\n}'


def test_scoring_rules_are_always_present(agent_audit):
    prompt = agent_audit.prompt_for({})
    for needle in ("0~100점", "측정에 없는 추측은 감점 사유가 아닙니다", "regression", "tool_execution",
                   "memory_recall", "latency", "최대 5개", "(A~F)"):
        assert needle in prompt


def test_empty_and_odd_facts_are_serialised_not_rejected(agent_audit):
    assert "측정값:\n{}\n\nJSON만" in agent_audit.prompt_for({})
    assert "측정값:\n[]\n\nJSON만" in agent_audit.prompt_for([])
    assert "측정값:\nnull\n\nJSON만" in agent_audit.prompt_for(None)


def test_key_order_is_kept_not_sorted(agent_audit):
    prompt = agent_audit.prompt_for({"b": 1, "a": 2})
    assert prompt.index('"b"') < prompt.index('"a"')


def test_braces_inside_facts_do_not_break_formatting(agent_audit):
    prompt = agent_audit.prompt_for({"text": "{braces} and {0} and %s"})
    assert '"text": "{braces} and {0} and %s"' in prompt


def test_same_facts_give_the_same_prompt(agent_audit):
    facts = {"home": {"ok": True, "ms": [1, 2, 3]}}
    assert agent_audit.prompt_for(facts) == agent_audit.prompt_for(dict(facts))


def test_nested_structures_are_indented_one_space_per_level(agent_audit):
    prompt = agent_audit.prompt_for({"a": {"b": [1]}})
    assert '{\n "a": {\n  "b": [\n   1\n  ]\n }\n}' in prompt


def test_non_serialisable_facts_raise_type_error(agent_audit):
    with pytest.raises(TypeError):
        agent_audit.prompt_for({"bad": {1, 2}})


def test_large_facts_are_not_truncated(agent_audit):
    facts = {"rows": list(range(5000))}
    assert agent_audit.prompt_for(facts).count("\n") > 5000
