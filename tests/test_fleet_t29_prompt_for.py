import pytest

import agent_audit


def test_prompt_for_contains_schema():
    """프롬프트에 JSON 스키마가 포함되어야 한다."""
    facts = {"score": 100}
    prompt = agent_audit.prompt_for(facts)
    assert "SCHEMA" in prompt or "JSON" in prompt


def test_prompt_for_includes_facts():
    """측정값이 프롬프트 본문에 포함되어야 한다."""
    facts = {"latency_ms": 42}
    prompt = agent_audit.prompt_for(facts)
    assert "42" in prompt


def test_prompt_for_returns_string():
    """prompt_for는 항상 문자열을 반환해야 한다."""
    prompt = agent_audit.prompt_for({})
    assert isinstance(prompt, str)
