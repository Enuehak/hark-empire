"""Offline checks for the live site monitor."""
import json
import threading
from unittest.mock import Mock

import agent_probe as probe
import agent_ui
import pytest


@pytest.mark.parametrize("status,delay,retry", [
    (503, None, True), (429, 0, True), (429, 60, False), (404, None, False),
])
def test_read_retries_within_deadline(monkeypatch, status, delay, retry):
    responses = Mock(side_effect=[{"status": status, "retry_after": delay}, {"status": 200}])
    monkeypatch.setattr(probe, "_get_once", responses)
    sleep = Mock()
    monkeypatch.setattr(probe.time, "sleep", sleep)
    result = probe.get("https://example.org")
    assert result["status"] == (200 if retry else status)
    assert responses.call_count == 1 + int(retry)
    assert sleep.call_count == int(retry)


def test_concurrent_reads_keep_order_and_isolate_invalid_rows(monkeypatch):
    barrier = threading.Barrier(4, timeout=3)

    def read(url, **kwargs):
        barrier.wait()
        return {"ok": True, "status": 200, "body": '{"ok":true}', "ms": 15}

    monkeypatch.setattr(probe, "get", read)
    sites = [{"path": f"/{i}", "name": str(i), "kind": "json"} for i in range(4)]
    rows = probe.run_probes([*sites, None], [{"vendor": "github"}])
    assert [row["name"] for row in rows[:4]] == ["0", "1", "2", "3"]
    assert [row["ok"] for row in rows] == [True] * 4 + [False, False]


@pytest.mark.parametrize("content,ok", [("OK\n", True), ("placeholder", False), ([], False),
                                        (["ok"], False), (" ", False)])
def test_chat_canary_requires_requested_word(monkeypatch, content, ok):
    response = {"choices": [{"message": {"content": content}}]}
    monkeypatch.setattr(probe, "post_chat", Mock(return_value={
        "body": json.dumps(response), "ok": True, "ms": 4, "status": 200}))
    row = probe.probe_model({"name": "test", "vendor": "pollinations", "model": "openai"})
    assert row["ok"] is ok


@pytest.mark.parametrize("summary,ok", [("총 48개", True), ("총 0개", False), ("", False)])
def test_handoff_must_agree_with_state(monkeypatch, summary, ok):
    monkeypatch.setattr(probe, "get", Mock(return_value={"ok": True, "body": summary}))
    snapshot = probe.handoff_snapshot([{"tasks_total": 48, "progress_pct": 68.4}])
    assert snapshot["ok"] is ok
    assert snapshot["state_tasks"] == 48


def test_default_ui_includes_handoff_and_custom_pages_still_work(monkeypatch):
    monkeypatch.delenv("UI_PAGES", raising=False)
    assert dict(agent_ui.pages())["handoff"] == "/relay/handoff"
    assert agent_ui.MARKERS["home"] == "Kortix"
    monkeypatch.setenv("UI_PAGES", "custom|/hello")
    assert agent_ui.pages() == [("custom", "/hello")]


@pytest.mark.parametrize("body,status,ok", [
    ('{"ok": true, "age_s": 2}', 200, True), ('{"ok": true, "age_s": null}', 200, True),
    ('{"ok": false, "age_s": 1}', 200, False), ('{"ok": true, "age_s": 7}', 200, False),
    ('{"ok": true, "age_s": "old"}', 200, False), ('["ok"]', 200, False), ("", 502, False),
])
def test_live_stream_health_must_be_fresh(monkeypatch, body, status, ok):
    monkeypatch.setattr(probe, "get", Mock(return_value={
        "ok": status == 200, "status": status, "body": body, "ms": 9}))
    entry = next(e for e in probe.with_live_media([]) if e["name"] == "mc-live-health")
    assert probe.probe_http(entry)["ok"] is ok


def test_live_media_rows_are_added_once_and_manifest_rows_win():
    custom = {"name": "mc-live-health", "path": "/custom"}
    rows = probe.with_live_media([{"name": "home", "path": "/"}, custom, None])
    assert rows[:3] == [{"name": "home", "path": "/"}, custom, None]
    assert [r["name"] for r in rows if isinstance(r, dict)].count("mc-live-health") == 1
    assert probe.with_live_media("bad") == probe.with_live_media([])
