"""Offline boundary tests for agent_audit.ask()."""

import agent_audit


def test_ask_github_without_token_returns_before_http(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setattr(
        agent_audit,
        "http_post",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("network path called")),
    )

    result = agent_audit.ask("github", "model", [])

    assert result == {"ok": False, "error": "no GITHUB_TOKEN"}


def test_ask_github_uses_gh_token_fallback(monkeypatch):
    calls = []
    monkeypatch.setenv("GITHUB_TOKEN", "")
    monkeypatch.setenv("GH_TOKEN", "test-token")
    monkeypatch.setattr(agent_audit, "http_post", lambda *args: calls.append(args) or {"ok": True})

    result = agent_audit.ask("github", "model", [{"role": "user", "content": "hi"}])

    assert result == {"ok": True}
    assert len(calls) == 1
    url, payload, headers = calls[0]
    assert url == agent_audit.GH_MODELS
    assert payload["model"] == "model"
    assert headers == {"Authorization": "Bearer test-token"}


def test_ask_pollinations_sets_referrer_and_uses_no_auth(monkeypatch):
    calls = []
    monkeypatch.setattr(agent_audit, "http_post", lambda *args: calls.append(args) or {"ok": True})

    result = agent_audit.ask("pollinations", "model", [])

    assert result == {"ok": True}
    assert len(calls) == 1
    url, payload, headers = calls[0]
    assert url == agent_audit.POLLINATIONS
    assert payload["referrer"] == "hark-empire-auto-agent"
    assert headers == {}


def test_ask_unknown_vendor_returns_error_without_http(monkeypatch):
    monkeypatch.setattr(
        agent_audit,
        "http_post",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("network path called")),
    )

    result = agent_audit.ask("unknown-vendor", "model", [])

    assert result == {"ok": False, "error": "unknown vendor unknown-vendor"}


def test_ask_openrouter_without_key_returns_before_http(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(
        agent_audit,
        "http_post",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("network path called")),
    )

    result = agent_audit.ask("openrouter", "model", [])

    assert result == {"ok": False, "error": "no OPENROUTER_API_KEY"}


def test_ask_kilo_without_key_returns_before_http(monkeypatch):
    monkeypatch.delenv("KILO_API_KEY", raising=False)
    monkeypatch.setattr(
        agent_audit,
        "http_post",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("network path called")),
    )

    result = agent_audit.ask("kilo", "model", [])

    assert result == {"ok": False, "error": "no KILO_API_KEY"}


def test_ask_nvidia_without_key_returns_before_http(monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.setattr(
        agent_audit,
        "http_post",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("network path called")),
    )

    result = agent_audit.ask("nvidia", "model", [])

    assert result == {"ok": False, "error": "no NVIDIA_API_KEY"}
