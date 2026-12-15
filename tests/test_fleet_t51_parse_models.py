import pytest
import models

def test_기본_쉼표_분리():
    """쉼표로 구분된 모델 목록을 순서대로 반환한다."""
    assert models.parse_models("gpt-4,claude,llama") == ["gpt-4", "claude", "llama"]

def test_빈값과_공백_제거():
    """빈 항목과 공백은 제거하고 각 항목의 공백을 제거한다."""
    assert models.parse_models("  gpt-4 , , claude ,, ") == ["gpt-4", "claude"]

def test_중복_제거_순서_유지():
    """중복 항목은 처음 등장만 남기고 순서를 유지한다."""
    assert models.parse_models("a,b,a,c,b") == ["a", "b", "c"]

def test_None과_빈문자열():
    """None과 빈 문자열은 빈 리스트를 반환한다."""
    assert models.parse_models(None) == []
    assert models.parse_models("") == []
    assert models.parse_models("   ") == []
