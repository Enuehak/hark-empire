"""agent_audit failure-path tests: transient vendor errors and disk errors must not cost the audit its verdicts.

Offline. urlopen and time.sleep are replaced; nothing here touches the network.
"""
import io
import json
import urllib.error

import agent_audit


class _Resp:
    status = 200

    def __init__(self, body=b'{"ok": true}'):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, _n=-1):
        return self._body


def _script(monkeypatch, outcomes):
    """urlopen that plays back outcomes in order; an Exception instance is raised, anything else returned."""
    calls = []
    sleeps = []
    queue = list(outcomes)

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(agent_audit.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(agent_audit.time, "sleep", lambda s: sleeps.append(s))
    return calls, sleeps


def _http_error(code):
    return urllib.error.HTTPError("https://x.test", code, "err", {}, io.BytesIO(b""))


def test_transient_503_is_retried_and_the_later_success_is_returned(monkeypatch):
    calls, sleeps = _script(monkeypatch, [_http_error(503), _http_error(502), _Resp()])

    res = agent_audit.http_post("https://x.test", {"a": 1}, {})

    assert res["ok"] is True and res["status"] == 200
    assert len(calls) == 3 and sleeps == [1.0, 2.0]


def test_rate_limit_that_never_clears_stops_after_three_attempts(monkeypatch):
    calls, _ = _script(monkeypatch, [_http_error(429)] * 5)

    res = agent_audit.http_post("https://x.test", {}, {})

    assert res["ok"] is False and res["error"] == "HTTP 429"
    assert len(calls) == 3


def test_client_errors_are_not_retried(monkeypatch):
    for code in (400, 401, 403, 404):
        calls, sleeps = _script(monkeypatch, [_http_error(code), _Resp()])
        res = agent_audit.http_post("https://x.test", {}, {})
        assert res["error"] == f"HTTP {code}"
        assert len(calls) == 1 and sleeps == []


def test_connection_error_is_retried(monkeypatch):
    calls, _ = _script(monkeypatch, [urllib.error.URLError("connection refused"), _Resp()])

    res = agent_audit.http_post("https://x.test", {}, {})

    assert res["ok"] is True and len(calls) == 2


def test_timeouts_are_returned_at_once(monkeypatch):
    calls, sleeps = _script(monkeypatch, [TimeoutError("slow"), _Resp()])
    res = agent_audit.http_post("https://x.test", {}, {})
    assert res["ok"] is False and res["error"].startswith("TimeoutError") and len(calls) == 1

    calls, sleeps = _script(monkeypatch, [urllib.error.URLError(TimeoutError("timed out")), _Resp()])
    res = agent_audit.http_post("https://x.test", {}, {})
    assert res["ok"] is False and len(calls) == 1 and sleeps == []


def test_attempts_one_disables_the_retry(monkeypatch):
    calls, sleeps = _script(monkeypatch, [_http_error(503), _Resp()])

    res = agent_audit.http_post("https://x.test", {}, {}, attempts=1)

    assert res["error"] == "HTTP 503" and len(calls) == 1 and sleeps == []


def test_zero_or_negative_attempts_still_make_one_call(monkeypatch):
    calls, _ = _script(monkeypatch, [_Resp()])

    assert agent_audit.http_post("https://x.test", {}, {}, attempts=0)["ok"] is True
    assert len(calls) == 1


def test_unserializable_payload_returns_an_error_instead_of_raising(monkeypatch):
    calls, _ = _script(monkeypatch, [_Resp()])

    res = agent_audit.http_post("https://x.test", {"x": object()}, {})

    assert res["ok"] is False and res["error"].startswith("TypeError") and calls == []


def _one_vendor_audit(monkeypatch, out):
    text = json.dumps({"score": 80, "deductions": [{"item": "slow", "why": "w", "fix": "f"}],
                       "strengths": ["s"], "summary": "ok"})
    body = json.dumps({"choices": [{"message": {"content": text}, "finish_reason": "stop"}]})
    monkeypatch.setattr(agent_audit, "panel", lambda: [("test", "m", "fam")])
    monkeypatch.setattr(agent_audit, "ask", lambda *a, **k: {"ok": True, "body": body})
    monkeypatch.setattr(agent_audit, "OUT", out)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)


def test_run_audit_keeps_the_verdicts_when_the_output_dir_is_unwritable(tmp_path, monkeypatch, capsys):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a directory")
    _one_vendor_audit(monkeypatch, blocker / "out")

    report = agent_audit.run_audit({}, {})

    assert report["panel_ok"] == 1 and report["median"] == 80
    shown = capsys.readouterr().out
    assert "audit-report.json not written" in shown and "audit-result.md not written" in shown
    assert "80/100" in shown


def test_run_audit_survives_an_unwritable_step_summary(tmp_path, monkeypatch, capsys):
    _one_vendor_audit(monkeypatch, tmp_path)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path))  # a directory: open(..., "a") fails

    report = agent_audit.run_audit({}, {})

    assert report["median"] == 80
    assert json.loads((tmp_path / "audit-report.json").read_text(encoding="utf-8"))["median"] == 80
    assert "not written" in capsys.readouterr().out


def test_run_audit_writes_utf8_files_and_appends_the_step_summary(tmp_path, monkeypatch):
    _one_vendor_audit(monkeypatch, tmp_path)
    summary = tmp_path / "step.md"
    summary.write_text("before\n", encoding="utf-8")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))

    agent_audit.run_audit({}, {})

    assert "블라인드 이종 AI 감사" in (tmp_path / "audit-result.md").read_bytes().decode("utf-8")
    text = summary.read_text(encoding="utf-8")
    assert text.startswith("before\n") and "블라인드 이종 AI 감사" in text


def test_write_helper_reports_success_and_failure(tmp_path):
    assert agent_audit._write(tmp_path / "a.txt", "x") is True
    assert agent_audit._write(tmp_path / "a.txt", "y", append=True) is True
    assert (tmp_path / "a.txt").read_text() == "xy"
    assert agent_audit._write(tmp_path / "missing" / "a.txt", "x") is False
