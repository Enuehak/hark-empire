"""T42: agent_audit.http_post() 오프라인 경계 테스트.

기존 test_audit_failure_paths.py 가 재시도/타임아웃/4xx 를 고정하므로, 여기서는
그 파일이 다루지 않는 입구 정규화(모양 틀린 인자에서도 예외 없이 오류 dict)와
요청 구성(메서드·본문·헤더 병합·timeout 전달·본문 디코딩 상한)만 고정한다.
네트워크는 쓰지 않는다: urlopen 과 time.sleep 을 monkeypatch 한다.
"""
import json
import math
import urllib.error

import agent_audit


class _Resp:
    def __init__(self, body=b'{"ok": true}', status=200):
        self._body = body
        self.status = status
        self.read_sizes = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n=-1):
        self.read_sizes.append(n)
        return self._body if n < 0 else self._body[:n]


def _capture(monkeypatch, outcomes):
    """urlopen 대역: (req, timeout) 를 기록하고 outcomes 를 순서대로 재생한다."""
    calls, sleeps = [], []
    queue = list(outcomes)

    def fake_urlopen(req, timeout=None):
        calls.append((req, timeout))
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(agent_audit.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(agent_audit.time, "sleep", lambda s: sleeps.append(s))
    return calls, sleeps


def test_malformed_headers_never_raise_and_defaults_are_sent(monkeypatch):
    for headers in (None, [("X-Test", "1")], "not-a-mapping", 42):
        calls, _ = _capture(monkeypatch, [_Resp()])
        res = agent_audit.http_post("https://x.test", {}, headers)
        assert res["ok"] is True
        sent = {k.lower(): v for k, v in calls[0][0].header_items()}
        assert sent["content-type"] == "application/json"
        assert sent["user-agent"] == agent_audit.UA
    # (키, 값) 쌍 목록은 dict 로 받아들여 그대로 실린다
    calls, _ = _capture(monkeypatch, [_Resp()])
    agent_audit.http_post("https://x.test", {}, [("X-Test", "1")])
    assert ("X-test", "1") in calls[0][0].header_items()


def test_caller_headers_override_defaults_and_body_is_json_post(monkeypatch):
    calls, _ = _capture(monkeypatch, [_Resp(status=201)])
    res = agent_audit.http_post(
        "https://x.test/path", {"msg": "안녕", "n": 1},
        {"Authorization": "Bearer t", "User-Agent": "custom/2"}, timeout=7)
    assert res["ok"] is True and res["status"] == 201
    req, timeout = calls[0]
    assert req.get_method() == "POST" and timeout == 7
    assert json.loads(req.data.decode("utf-8")) == {"msg": "안녕", "n": 1}
    sent = {k.lower(): v for k, v in req.header_items()}
    assert sent["authorization"] == "Bearer t" and sent["user-agent"] == "custom/2"


def test_malformed_attempts_are_normalized_not_raised(monkeypatch):
    down = lambda: urllib.error.URLError("connection refused")  # noqa: E731
    calls, _ = _capture(monkeypatch, [down(), down(), _Resp()])
    assert agent_audit.http_post("https://x.test", {}, {}, attempts=2.9)["ok"] is False
    assert len(calls) == 2  # float 은 내림해 2회
    calls, _ = _capture(monkeypatch, [down(), _Resp()])
    assert agent_audit.http_post("https://x.test", {}, {}, attempts="2")["ok"] is True
    assert len(calls) == 2
    calls, _ = _capture(monkeypatch, [down(), down(), down(), _Resp()])
    assert agent_audit.http_post("https://x.test", {}, {}, attempts="many")["ok"] is False
    assert len(calls) == 3  # 해석 불가면 기본 3회


def test_malformed_pause_never_reaches_sleep(monkeypatch):
    down = lambda: urllib.error.URLError("connection refused")  # noqa: E731
    for pause, expected in ((-1, [0.0, 0.0]), (math.nan, [0.0, 0.0]),
                            (math.inf, [0.0, 0.0]), ("x", [1.0, 2.0])):
        _, sleeps = _capture(monkeypatch, [down(), down(), _Resp()])
        res = agent_audit.http_post("https://x.test", {}, {}, pause=pause)
        assert res["ok"] is True and sleeps == expected


def test_unusable_url_returns_error_dict_without_calling_urlopen(monkeypatch):
    for url in ("not a url", "", None, 42):
        calls, _ = _capture(monkeypatch, [_Resp()])
        res = agent_audit.http_post(url, {}, {})
        assert res["ok"] is False and res["status"] == 0 and res["error"]
        assert calls == []


def test_body_is_capped_and_invalid_utf8_is_replaced(monkeypatch):
    resp = _Resp(body=b"ok-\xff\xfe-end")
    _capture(monkeypatch, [resp])
    res = agent_audit.http_post("https://x.test", {}, {})
    assert res["ok"] is True and resp.read_sizes == [200000]
    assert res["body"].startswith("ok-") and res["body"].endswith("-end")
    assert "�" in res["body"]


def test_long_error_messages_are_truncated_to_120_chars(monkeypatch):
    _capture(monkeypatch, [OSError("x" * 500)])
    res = agent_audit.http_post("https://x.test", {}, {}, attempts=1)
    assert res["ok"] is False
    assert res["error"] == "OSError: " + "x" * 120


def test_non_string_header_keys_are_dropped_not_raised(monkeypatch):
    # int·None·bytes 키는 urllib Request 가 capitalize() 에서 AttributeError 로
    # 죽는다. 그런 항목만 버리고 유효한 헤더와 기본값은 그대로 나가야 한다.
    calls, _ = _capture(monkeypatch, [_Resp()])
    res = agent_audit.http_post(
        "https://x.test", {},
        {42: "x", None: "y", b"X-Bytes": "z", "": "empty", "X-Good": "1"})
    assert res["ok"] is True
    sent = {k.lower(): v for k, v in calls[0][0].header_items()}
    assert sent["x-good"] == "1"
    assert sent["content-type"] == "application/json"
    assert sent["user-agent"] == agent_audit.UA
    assert set(sent) == {"content-type", "user-agent", "x-good"}


def test_crlf_in_header_key_or_value_is_dropped(monkeypatch):
    # CR/LF 가 든 키·값은 헤더 인젝션이다. 해당 항목만 버리고 나머지는 살린다.
    calls, _ = _capture(monkeypatch, [_Resp()])
    res = agent_audit.http_post(
        "https://x.test", {},
        {"X-Bad\nInjected": "1", "X-Also-Bad": "v\r\nInjected: y",
         "X:Colon": "1", "X-Good": "ok"})
    assert res["ok"] is True
    sent = {k.lower(): v for k, v in calls[0][0].header_items()}
    assert sent["x-good"] == "ok"
    assert set(sent) == {"content-type", "user-agent", "x-good"}


def test_header_values_are_coerced_or_dropped(monkeypatch):
    # 숫자 값은 문자열로 맞춰 보내고, None·bytes·컨테이너 값은 버린다.
    calls, _ = _capture(monkeypatch, [_Resp()])
    res = agent_audit.http_post(
        "https://x.test", {},
        {"X-Num": 42, "X-Float": 1.5, "X-None": None,
         "X-Bytes": b"raw", "X-List": ["a"], "X-Dict": {"a": 1}})
    assert res["ok"] is True
    sent = {k.lower(): v for k, v in calls[0][0].header_items()}
    assert sent["x-num"] == "42" and sent["x-float"] == "1.5"
    assert set(sent) == {"content-type", "user-agent", "x-num", "x-float"}
