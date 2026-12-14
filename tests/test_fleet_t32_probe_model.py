import pytest
import agent_probe

def test_probe_model_kortix_registry(monkeypatch):
    """kortix vendor는 registry 경로에 대해 GET 요청을 수행한다."""
    mock_get = lambda url: {"status": 200, "ms": 100, "ok": True, "body": "data"}
    monkeypatch.setattr(agent_probe, "get", mock_get)
    entry = {"vendor": "kortix", "name": "test-model", "path": "/api/test"}
    result = agent_probe.probe_model(entry)
    assert result["name"] == "test-model"
    assert result["kind"] == "registry"
    assert result["ok"] is True
    assert result["status"] == 200

def test_probe_model_github_no_token(monkeypatch):
    """GITHUB_TOKEN이 없으면 모델 요청 실패로 반환된다."""
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    entry = {"vendor": "github", "name": "gh-model", "model": "gpt-4"}
    result = agent_probe.probe_model(entry)
    assert result["ok"] is False
    assert "no GITHUB_TOKEN" in result["error"]

def test_probe_model_unknown_vendor():
    """지정되지 않은 vendor는 에러를 반환한다."""
    entry = {"vendor": "unknown", "name": "unknown-model"}
    result = agent_probe.probe_model(entry)
    assert result["ok"] is False
    assert "unknown vendor" in result["error"]
