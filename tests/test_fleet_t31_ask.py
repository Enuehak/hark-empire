import pytest
import agent_audit


def test_알수없는_벤더는_오류를_반환한다(monkeypatch):
    """알 수 없는 vendor는 네트워크 호출 없이 오류를 반환한다."""
    def fail_http_post(*args, **kwargs):
        raise AssertionError("http_post가 호출되면 안 된다")
    monkeypatch.setattr(agent_audit, "http_post", fail_http_post)
    result = agent_audit.ask("unknown_vendor", "some-model", [{"role": "user", "content": "hi"}])
    assert result == {"ok": False, "error": "unknown vendor unknown_vendor"}


def test_토큰_없는_벤더들은_오류를_반환한다(monkeypatch):
    """각 벤더의 API 키가 없으면 http_post 없이 오류를 반환한다."""
    def fail_http_post(*args, **kwargs):
        raise AssertionError("http_post가 호출되면 안 된다")
    monkeypatch.setattr(agent_audit, "http_post", fail_http_post)
    for env_name in ("GITHUB_TOKEN", "GH_TOKEN", "OPENROUTER_API_KEY", "KILO_API_KEY", "NVIDIA_API_KEY"):
        monkeypatch.delenv(env_name, raising=False)
    messages = [{"role": "user", "content": "hi"}]
    assert agent_audit.ask("github", "m", messages) == {"ok": False, "error": "no GITHUB_TOKEN"}
    assert agent_audit.ask("openrouter", "m", messages) == {"ok": False, "error": "no OPENROUTER_API_KEY"}
    assert agent_audit.ask("kilo", "m", messages) == {"ok": False, "error": "no KILO_API_KEY"}
    assert agent_audit.ask("nvidia", "m", messages) == {"ok": False, "error": "no NVIDIA_API_KEY"}


def test_github_토큰_폴백과_기본_페이로드를_전달한다(monkeypatch):
    """GITHUB_TOKEN이 없을 때 GH_TOKEN을 사용하고 기본 페이로드를 전달한다."""
    calls = []
    def fake_http_post(url, payload, headers):
        calls.append((url, payload, headers))
        return {"ok": True}
    monkeypatch.setattr(agent_audit, "http_post", fake_http_post)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GH_TOKEN", "gh-secret")
    messages = [{"role": "user", "content": "hello"}]
    result = agent_audit.ask("github", "gpt-test", messages)
    assert result == {"ok": True}
    assert len(calls) == 1
    url, payload, headers = calls[0]
    assert url == agent_audit.GH_MODELS
    assert payload == {"model": "gpt-test", "messages": messages, "max_tokens": 900, "temperature": 0.1}
    assert headers == {"Authorization": "Bearer gh-secret"}


def test_pollinations는_referrer를_추가한다(monkeypatch):
    """pollinations는 referrer를 페이로드에 추가하고 빈 헤더로 호출한다."""
    calls = []
    def fake_http_post(url, payload, headers):
        calls.append((url, payload, headers))
        return {"ok": True, "data": "x"}
    monkeypatch.setattr(agent_audit, "http_post", fake_http_post)
    messages = [{"role": "user", "content": "hi"}]
    result = agent_audit.ask("pollinations", "m1", messages, max_tokens=10, temperature=0.5)
    assert result == {"ok": True, "data": "x"}
    url, payload, headers = calls[0]
    assert url == agent_audit.POLLINATIONS
    assert payload == {"model": "m1", "messages": messages, "max_tokens": 10, "temperature": 0.5, "referrer": "hark-empire-auto-agent"}
    assert headers == {}


def test_키가_있는_벤더들은_인증_헤더를_전달한다(monkeypatch):
    """openrouter, kilo, nvidia는 각 API 키로 Bearer 인증 헤더를 전달한다."""
    calls = []
    def fake_http_post(url, payload, headers):
        calls.append((url, payload, headers))
        return {"ok": True}
    monkeypatch.setattr(agent_audit, "http_post", fake_http_post)
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("KILO_API_KEY", "kilo-key")
    monkeypatch.setenv("NVIDIA_API_KEY", "nv-key")
    messages = [{"role": "user", "content": "hi"}]
    assert agent_audit.ask("openrouter", "m", messages) == {"ok": True}
    assert agent_audit.ask("kilo", "m", messages) == {"ok": True}
    assert agent_audit.ask("nvidia", "m", messages) == {"ok": True}
    assert calls[0][0] == agent_audit.OPENROUTER
    assert calls[0][2] == {"Authorization": "Bearer or-key"}
    assert calls[1][0] == agent_audit.KILO
    assert calls[1][2] == {"Authorization": "Bearer kilo-key"}
    assert calls[2][0] == agent_audit.NVIDIA
    assert calls[2][2] == {"Authorization": "Bearer nv-key"}
