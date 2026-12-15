"""swarm 경계 테스트 (relay 2113 w3) — now/curl_phases/mask/build_ops, 네트워크 없음."""
import re
from types import SimpleNamespace

import swarm


def test_now_is_utc_iso_z_format():
    value = swarm.now()
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value)


def test_curl_phases_zero_or_negative_n_makes_no_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(swarm.subprocess, "run",
                        lambda *a, **k: calls.append((a, k)))
    monkeypatch.setattr(swarm.time, "sleep", lambda s: calls.append(s))
    assert swarm.curl_phases("https://example.invalid", n=0) == []
    assert swarm.curl_phases("https://example.invalid", n=-3) == []
    assert calls == []


def test_curl_phases_success_rounds_seconds_to_ms(monkeypatch):
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        seen["kwargs"] = kwargs
        return SimpleNamespace(
            returncode=0, stderr="",
            stdout="200 0.0014 0.0026 0 0.1236 0.2")

    monkeypatch.setattr(swarm.subprocess, "run", fake_run)
    monkeypatch.setattr(swarm.time, "sleep", lambda s: None)
    assert swarm.curl_phases("https://example.invalid/x", n=1) == [
        {"code": "200", "dns": 1, "connect": 3, "tls": 0,
         "ttfb": 124, "total": 200}]
    assert seen["cmd"][-1] == "https://example.invalid/x"
    assert seen["kwargs"]["timeout"] == 40


def test_curl_phases_bad_output_nonzero_and_exception_become_err(monkeypatch):
    outcomes = iter([
        SimpleNamespace(returncode=0, stdout="200 0.1", stderr=""),
        SimpleNamespace(returncode=7, stdout="", stderr="x" * 200),
        OSError("boom"),
    ])

    def fake_run(cmd, **kwargs):
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    sleeps = []
    monkeypatch.setattr(swarm.subprocess, "run", fake_run)
    monkeypatch.setattr(swarm.time, "sleep", sleeps.append)
    got = swarm.curl_phases("https://example.invalid", n=3)
    assert got[0] == {"code": "ERR", "error": "curl failed"}
    assert got[1] == {"code": "ERR", "error": "x" * 120}
    assert got[2] == {"code": "ERR", "error": "OSError: boom"}
    assert sleeps == [0.4, 0.4]  # spaced between samples, none after the last


def test_mask_whitespace_only_unicode_and_inner_spaces():
    assert swarm.mask("   \t\n  ") == "…"
    assert swarm.mask("가나다라마바사아자") == "가나다라…(9자)"
    assert swarm.mask("  ab cd ef gh  ") == "ab c…(11자)"


def test_build_ops_skips_secret_errors_but_counts_all_findings():
    shards = [{"shard": "s", "ok": True, "findings": [
        {"severity": "error", "area": "quality",
         "item": "비밀값 의심 1건", "detail": "d"},
        {"severity": "info", "area": "ui", "item": "참고", "detail": "d"},
        {"severity": "error", "area": "ui", "item": "겹침 발생",
         "detail": "본문", "fix": "간격 조정"},
    ]}]
    ops = swarm.build_ops(shards)
    assert ops["findings"] == 3
    assert len(ops["actions"]) == 1
    assert ops["actions"][0]["kind"] == "ui_polish"
    assert [i["item"] for i in ops["actions"][0]["items"]] == ["겹침 발생"]
    assert "- 겹침 발생: 본문 → 간격 조정" in ops["actions"][0]["prompt"]
