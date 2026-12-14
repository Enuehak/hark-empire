import pytest
import agent_probe

def test_probe_http_정상_응답_확인(monkeypatch):
    """HTTP 요청이 정상적으로 응답될 때 ok가 True인지 검증한다."""
    monkeypatch.setattr(agent_probe, "BASE", "http://example.com")
    monkeypatch.setattr(agent_probe, "get", lambda url, max_bytes: {"status": 200, "ms": 100, "ok": True, "body": "OK"})
    entry = {"name": "test", "path": "/health", "expect": "OK"}
    result = agent_probe.probe_http(entry)
    assert result["ok"] is True
    assert result["status"] == 200

def test_probe_http_예상_텍스트_불일치_실패(monkeypatch):
    """예상 텍스트가 응답 본문에 없으면 ok가 False인지 검증한다."""
    monkeypatch.setattr(agent_probe, "BASE", "http://example.com")
    monkeypatch.setattr(agent_probe, "get", lambda url, max_bytes: {"status": 200, "ms": 100, "ok": True, "body": "Hello"})
    entry = {"name": "test", "path": "/hello", "expect": "World"}
    result = agent_probe.probe_http(entry)
    assert result["ok"] is False
    assert result["expect_found"] is False

def test_probe_http_budget_초과_실패(monkeypatch):
    """요청 시간이 예산을 초과하면 within_budget가 False인지 검증한다."""
    monkeypatch.setattr(agent_probe, "BASE", "http://example.com")
    monkeypatch.setattr(agent_probe, "get", lambda url, max_bytes: {"status": 200, "ms": 5000, "ok": True, "body": "OK"})
    entry = {"name": "test", "path": "/slow", "budget_ms": 3000}
    result = agent_probe.probe_http(entry)
    assert result["within_budget"] is False
