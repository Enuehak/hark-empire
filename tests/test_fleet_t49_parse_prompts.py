import pytest
import scripts.models as models


def test_parse_prompts_basic():
    """기본 프롬프트 파싱"""
    result = models.parse_prompts("prompt1\nprompt2\nprompt3")
    assert result == ["prompt1", "prompt2", "prompt3"]


def test_parse_prompts_blank_lines_dropped():
    """공백 라인 드랍"""
    result = models.parse_prompts("prompt1\n\n\nprompt2")
    assert result == ["prompt1", "prompt2"]


def test_parse_prompts_empty_fallback():
    """빈 문자열은 DEFAULT fallback"""
    result = models.parse_prompts("")
    assert result == list(models.DEFAULT)
