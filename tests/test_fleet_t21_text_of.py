import pytest
import agent_audit

def test_text_of_success():
    """정상 응답에서 텍스트 추출 테스트"""
    res = {"ok": True, "body": '{"choices": [{"message": {"content": "test"}}]}' }
    assert agent_audit.text_of(res) == "test"

def test_text_of_missing_ok():
    """'ok' 키가 없는 경우 빈 문자열 반환 테스트"""
    res = {"body": '{"choices": [{"message": {"content": "test"}}]}' }
    assert agent_audit.text_of(res) == ""

def test_text_of_invalid_json():
    """잘못된 JSON 형식의 응답 처리 테스트"""
    res = {"ok": True, "body": "invalid json" }
    assert agent_audit.text_of(res) == ""

def test_text_of_empty_content():
    """빈 content 필드 처리 테스트"""
    res = {"ok": True, "body": '{"choices": [{"message": {"content": ""}}]}' }
    assert agent_audit.text_of(res) == ""

def test_text_of_missing_keys():
    """필수 키가 누락된 응답 처리 테스트"""
    res = {"ok": True, "body": '{"choices": [{}]}' }
    assert agent_audit.text_of(res) == ""
