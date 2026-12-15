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


def test_probe_http_익명_게이트_정확한_상태와_지연_경계(monkeypatch):
    """익명 401 게이트는 기대 상태와 정확한 지연 한도에서 통과한다."""
    monkeypatch.setattr(agent_probe, "BASE", "http://example.com")
    monkeypatch.setattr(agent_probe, "get", lambda url, max_bytes: {
        "status": 401, "ms": 3000, "ok": False, "body": ""
    })
    entry = {"name": "private", "path": "/private", "expect_status": 401, "budget_ms": 3000}
    result = agent_probe.probe_http(entry)
    assert result["ok"] is True
    assert result["gated"] is True
    assert result["within_budget"] is True
    assert result["expect_found"] is True


def test_probe_http_익명_게이트_다른_상태는_실패(monkeypatch):
    """기대 상태 401에 403이 오면 게이트가 통과하지 않는다."""
    monkeypatch.setattr(agent_probe, "BASE", "http://example.com")
    monkeypatch.setattr(agent_probe, "get", lambda url, max_bytes: {
        "status": 403, "ms": 20, "ok": False, "body": ""
    })
    entry = {"name": "private", "path": "/private", "expect_status": 401}
    result = agent_probe.probe_http(entry)
    assert result["ok"] is False
    assert result["gated"] is True
    assert result["error"] == "expected HTTP 401, got 403"


def test_probe_http_json_max가_정확히_같으면_통과(monkeypatch):
    """JSON 숫자 제한은 최댓값과 같은 값을 허용한다."""
    monkeypatch.setattr(agent_probe, "BASE", "http://example.com")
    monkeypatch.setattr(agent_probe, "get", lambda url, max_bytes: {
        "status": 200, "ms": 10, "ok": True, "body": '{"ok": true, "age_s": 6}'
    })
    entry = {
        "name": "health", "path": "/health", "kind": "json",
        "expect": '"ok": true', "truthy": ["ok"], "max": {"age_s": 6},
    }
    result = agent_probe.probe_http(entry)
    assert result["ok"] is True
    assert result["expect_found"] is True


def test_probe_http_json_max는_boolean을_숫자로_취급하지_않음(monkeypatch):
    """JSON true는 파이썬에서 int 하위 타입이어도 숫자 제한을 통과하지 않는다."""
    monkeypatch.setattr(agent_probe, "BASE", "http://example.com")
    monkeypatch.setattr(agent_probe, "get", lambda url, max_bytes: {
        "status": 200, "ms": 10, "ok": True, "body": '{"ok": true, "age_s": true}'
    })
    entry = {
        "name": "health", "path": "/health", "kind": "json",
        "expect": '"ok": true', "truthy": ["ok"], "max": {"age_s": 6},
    }
    result = agent_probe.probe_http(entry)
    assert result["ok"] is False
    assert result["expect_found"] is False
