"""T24 — scripts/agent_code.py:ask() 오프라인 경계 테스트.

ask()는 벤더별 분기(github / pollinations / 그 외)와 토큰 유무 분기를 가진다.
네트워크·subprocess 없이 monkeypatch로 _post 호출 인자와 반환값만 고정한다.
"""
import pytest

import agent_code


@pytest.fixture
def captured(monkeypatch):
    """_post를 가로채 (url, payload, headers, timeout)를 기록하고 고정 응답을 돌려준다."""
    calls = []

    def fake_post(url, payload, headers, timeout=90):
        calls.append({"url": url, "payload": payload, "headers": headers, "timeout": timeout})
        return {"ok": True, "status": 200, "ms": 1, "body": "{}"}

    monkeypatch.setattr(agent_code, "_post", fake_post)
    return calls


def test_github_without_token_returns_error_and_skips_post(monkeypatch, captured):
    """경계: GITHUB_TOKEN·GH_TOKEN 둘 다 없으면 _post를 부르지 않고 에러를 돌려준다."""
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)

    res = agent_code.ask("github", "gpt-4o", [{"role": "user", "content": "hi"}])

    assert res == {"ok": False, "error": "no GITHUB_TOKEN"}
    assert captured == []


def test_github_empty_token_string_is_treated_as_missing(monkeypatch, captured):
    """경계: 토큰이 빈 문자열이면 falsy이므로 여전히 미설정으로 취급한다."""
    monkeypatch.setenv("GITHUB_TOKEN", "")
    monkeypatch.delenv("GH_TOKEN", raising=False)

    res = agent_code.ask("github", "gpt-4o", [])

    assert res["ok"] is False
    assert res["error"] == "no GITHUB_TOKEN"
    assert captured == []


def test_github_with_token_posts_to_models_endpoint(monkeypatch, captured):
    """정상: 토큰이 있으면 GH_MODELS로 Bearer 인증과 함께 전송한다."""
    monkeypatch.setenv("GITHUB_TOKEN", "tok-123")
    monkeypatch.delenv("GH_TOKEN", raising=False)
    messages = [{"role": "user", "content": "hello"}]

    res = agent_code.ask("github", "gpt-4o", messages, max_tokens=10, temperature=0.0)

    assert res["ok"] is True
    assert len(captured) == 1
    call = captured[0]
    assert call["url"] == agent_code.GH_MODELS
    assert call["headers"]["Authorization"] == "Bearer tok-123"
    assert call["payload"] == {
        "model": "gpt-4o",
        "messages": messages,
        "max_tokens": 10,
        "temperature": 0.0,
    }


def test_github_falls_back_to_gh_token(monkeypatch, captured):
    """경계: GITHUB_TOKEN이 없고 GH_TOKEN만 있어도 그 값으로 인증한다."""
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GH_TOKEN", "gh-fallback")

    agent_code.ask("github", "m", [])

    assert captured[0]["headers"]["Authorization"] == "Bearer gh-fallback"


def test_pollinations_posts_with_referrer_and_no_auth(captured):
    """정상: pollinations는 referrer를 싣고 인증 헤더 없이 전송한다."""
    messages = [{"role": "user", "content": "x"}]

    res = agent_code.ask("pollinations", "openai", messages)

    assert res["ok"] is True
    call = captured[0]
    assert call["url"] == agent_code.POLLINATIONS
    assert call["headers"] == {}
    assert call["payload"]["referrer"] == "hark-empire-auto-agent"
    assert call["payload"]["model"] == "openai"
    assert call["payload"]["messages"] == messages


def test_defaults_are_applied_when_omitted(captured):
    """경계: max_tokens·temperature를 생략하면 기본값 2200·0.2가 그대로 실린다."""
    agent_code.ask("pollinations", "m", [])

    payload = captured[0]["payload"]
    assert payload["max_tokens"] == 2200
    assert payload["temperature"] == 0.2


def test_unknown_vendor_returns_error_and_skips_post(captured):
    """경계: 알 수 없는 벤더는 _post를 부르지 않고 벤더명을 담은 에러를 돌려준다."""
    res = agent_code.ask("nope", "m", [])

    assert res == {"ok": False, "error": "unknown vendor nope"}
    assert captured == []


def test_empty_vendor_is_unknown(captured):
    """경계: 빈 문자열 벤더도 unknown 분기로 떨어진다."""
    res = agent_code.ask("", "m", [])

    assert res["ok"] is False
    assert res["error"] == "unknown vendor "
    assert captured == []
