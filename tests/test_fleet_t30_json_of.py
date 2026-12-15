import pytest
import agent_audit

def test_json_of_empty_string():
    """빈 문자열 입력 시 None 반환 테스트"""
    assert agent_audit.json_of("") is None

def test_json_of_valid_json():
    """유효한 JSON 문자열 파싱 테스트"""
    input_text = '{"key": "value"}'
    result = agent_audit.json_of(input_text)
    assert isinstance(result, dict)
    assert result == {"key": "value"}
