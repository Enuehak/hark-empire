"""Offline checks for acknowledgement order, background status and recurring messages."""

import io
import json
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
from hark_tasks import background, bg_spawn, bg_status, scheduler
from hark_tasks.memory import append_memory


@pytest.fixture(autouse=True)
def memory(tmp_path, monkeypatch):
    path = tmp_path / "state/memory.md"
    monkeypatch.setenv("HARK_MEMORY_PATH", str(path))
    return path


def finished(job_id):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        snapshot = bg_status(job_id)
        if snapshot.state in {"succeeded", "failed"}:
            return snapshot
        time.sleep(0.005)
    pytest.fail("job did not finish")


def test_reply_precedes_work_and_spawn_returns_while_running(memory):
    replies = []
    started = threading.Event()
    release = threading.Event()

    def reply(line):
        assert len(line.splitlines()) == 1
        job_id = line.split("[")[1].rstrip("]")
        assert bg_status(job_id).state == "queued"
        replies.append(line)

    def work():
        assert len(replies) == 1
        started.set()
        assert release.wait(3)
        return "private result"

    try:
        job_id = bg_spawn(work, reply=reply, label="리포트")
        assert started.wait(2)
        assert len(replies) == 1 and job_id in replies[0]
        assert bg_status(job_id).state == "running"
    finally:
        release.set()
    status = finished(job_id)
    assert status.state == "succeeded" and status.result == "private result"
    entry = memory.read_text()
    assert f"리포트 [{job_id}] succeeded" in entry
    assert "private result" not in entry


def test_coroutine_and_default_one_line_reply(capsys):
    async def work():
        return 42

    job_id = bg_spawn(work)
    assert finished(job_id).result == 42
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1 and job_id in lines[0]


def test_failed_reply_does_not_start_job(monkeypatch):
    submit = Mock()
    monkeypatch.setattr(background._pool, "submit", submit)
    reply = Mock(side_effect=ConnectionError)
    with pytest.raises(ConnectionError):
        bg_spawn(Mock(), reply=reply)
    submit.assert_not_called()
    with pytest.raises(KeyError):
        bg_status(reply.call_args.args[0].split("[")[1].rstrip("]"))


def test_failed_work_records_type_only(memory):
    job_id = bg_spawn(Mock(side_effect=ValueError("private details")))
    status = finished(job_id)
    assert status.state == "failed" and status.error == "ValueError"
    entry = memory.read_text()
    assert job_id in entry and "failed" in entry
    assert "private details" not in entry


def test_history_eviction_keeps_active_job(monkeypatch):
    monkeypatch.setattr(background, "_jobs", {})
    monkeypatch.setattr(background, "_finished", deque())
    monkeypatch.setattr(background, "_HISTORY", 1)
    started = threading.Event()
    release = threading.Event()

    def work():
        started.set()
        return release.wait(3)

    active = bg_spawn(work)
    try:
        assert started.wait(2)
        first = bg_spawn(lambda: 1)
        assert finished(first).result == 1
        assert finished(bg_spawn(lambda: 2)).result == 2
        with pytest.raises(KeyError):
            bg_status(first)
        assert bg_status(active).state == "running"
    finally:
        release.set()
        assert finished(active).result is True


def test_concurrent_memory_appends_preserve_existing_bytes(memory):
    memory.parent.mkdir()
    memory.write_bytes(b"# original\r\nold")
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(append_memory, [f"entry\n{i}" for i in range(50)]))
    assert memory.read_bytes().startswith(b"# original\r\nold\n")
    entries = memory.read_text().splitlines()[2:]
    assert len(entries) == 50
    assert {line.split(" entry ")[1] for line in entries} == {str(i) for i in range(50)}


def test_unwritable_memory_preserves_work_result_and_send_count(memory, caplog):
    memory.mkdir(parents=True)
    status = finished(bg_spawn(lambda: 7))
    assert status.result == 7 and status.memory_error == "IsADirectoryError"
    send = Mock()
    stop = Mock()
    stop.wait.side_effect = [False, True]
    scheduler.run_schedule(60, lambda: "report", send, stop=stop)
    send.assert_called_once_with("report")
    assert "append failed" in caplog.text


@pytest.fixture
def telegram(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "12345:secret-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    transport = Mock()
    monkeypatch.setattr(scheduler, "urlopen", transport)
    return transport


def response(result):
    return io.BytesIO(json.dumps({"ok": True, "result": result}).encode())


def test_scheduled_messages_verify_bot_once_and_append(telegram, memory):
    telegram.side_effect = [
        response({"is_bot": True, "username": "Geminiforjake_bot"}),
        response({"message_id": 1}),
        response({"message_id": 2}),
    ]
    stop = Mock()
    stop.wait.side_effect = [False, False, True]
    messages = iter(["첫 번째", "두 번째"])
    scheduler.run_schedule(
        3600, messages.__next__, scheduler.telegram_sender(), stop=stop
    )
    assert [call.args for call in stop.wait.call_args_list] == [(3600,)] * 3
    requests = [call.args[0] for call in telegram.call_args_list]
    assert [req.full_url.rsplit("/", 1)[1] for req in requests] == [
        "getMe",
        "sendMessage",
        "sendMessage",
    ]
    assert all(req.get_method() == "POST" for req in requests)
    assert json.loads(requests[1].data) == {"chat_id": "123", "text": "첫 번째"}
    entries = memory.read_text().splitlines()
    assert len(entries) == 2
    assert entries[0].endswith("@Geminiforjake_bot sent 첫 번째")
    assert entries[1].endswith("@Geminiforjake_bot sent 두 번째")


def test_incorrect_bot_never_sends(telegram):
    telegram.return_value = response({"is_bot": True, "username": "another_bot"})
    with pytest.raises(scheduler.TelegramError, match="Geminiforjake_bot"):
        scheduler.telegram_sender()("hello")
    assert telegram.call_count == 1


@pytest.mark.parametrize(
    "api_response",
    [
        {"ok": False, "description": "12345:secret-token invalid"},
        {"ok": True, "result": []},
        {"ok": True, "result": {"is_bot": False, "username": "Geminiforjake_bot"}},
    ],
)
def test_invalid_getme_response_never_sends(telegram, api_response):
    telegram.return_value = io.BytesIO(json.dumps(api_response).encode())
    with pytest.raises(scheduler.TelegramError):
        scheduler.telegram_sender()("hello")
    assert telegram.call_count == 1


def test_getme_transport_error_does_not_expose_token(telegram):
    telegram.side_effect = TimeoutError("12345:secret-token")
    with pytest.raises(scheduler.TelegramError, match="getMe failed") as error:
        scheduler.telegram_sender()("hello")
    assert "12345:secret-token" not in str(error.value)
    telegram.assert_called_once()


def test_invalid_token_fails_before_network(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "not/a/valid-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    transport = Mock()
    monkeypatch.setattr(scheduler, "urlopen", transport)
    with pytest.raises(ValueError, match="valid TELEGRAM_BOT_TOKEN"):
        scheduler.telegram_sender()
    transport.assert_not_called()


def test_concurrent_first_sends_verify_bot_once(telegram):
    calls = []
    calls_lock = threading.Lock()

    def transport(request, timeout):
        method = request.full_url.rsplit("/", 1)[1]
        with calls_lock:
            calls.append(method)
        if method == "getMe":
            time.sleep(0.02)
            return response({"is_bot": True, "username": "Geminiforjake_bot"})
        return response({"message_id": 1})

    telegram.side_effect = transport
    send = scheduler.telegram_sender()
    gate = threading.Barrier(8)

    def send_at_once(_):
        gate.wait(timeout=2)
        send("hello")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(send_at_once, range(8)))

    assert calls.count("getMe") == 1
    assert calls.count("sendMessage") == 8


def test_missing_chat_fails_before_network(monkeypatch, telegram):
    monkeypatch.delenv("TELEGRAM_CHAT_ID")
    with pytest.raises(ValueError, match="TELEGRAM_CHAT_ID"):
        scheduler.telegram_sender()
    telegram.assert_not_called()


def test_failed_send_does_not_leak_or_stop_next_tick(telegram, memory, caplog):
    telegram.side_effect = [
        response({"is_bot": True, "username": "Geminiforjake_bot"}),
        TimeoutError("test-token"),
        io.BytesIO(b'{"ok":false,"description":"test-token"}'),
        response({"message_id": 3}),
    ]
    stop = Mock()
    stop.wait.side_effect = [False, False, False, True]
    scheduler.run_schedule(5, lambda: "ping", scheduler.telegram_sender(), stop=stop)
    history = memory.read_text()
    assert history.count("failed") == 2 and history.count("sent ping") == 1
    assert "test-token" not in history + caplog.text


@pytest.mark.parametrize("interval", [0, -1, float("nan"), float("inf")])
def test_invalid_interval(interval):
    with pytest.raises(ValueError):
        scheduler.run_schedule(interval, lambda: "ping", Mock())


def test_already_stopped_schedule_is_idle(memory):
    stop = threading.Event()
    stop.set()
    send = Mock()
    scheduler.run_schedule(60, lambda: "ping", send, stop=stop)
    send.assert_not_called()
    assert not memory.exists()


def test_full_queue_is_refused_before_the_reply(monkeypatch):
    submit = Mock()
    monkeypatch.setattr(background._pool, "submit", submit)
    monkeypatch.setattr(background, "_jobs", {})
    monkeypatch.setattr(background, "_finished", deque())
    monkeypatch.setattr(background, "_MAX_PENDING", 0)
    reply = Mock()
    with pytest.raises(RuntimeError, match="queue full"):
        bg_spawn(Mock(), reply=reply)
    reply.assert_not_called()
    submit.assert_not_called()
    assert background._jobs == {}


class _Awaitable:
    def __await__(self):
        yield


def test_awaitable_reply_that_is_not_a_coroutine_is_still_refused(monkeypatch):
    submit = Mock()
    monkeypatch.setattr(background._pool, "submit", submit)
    monkeypatch.setattr(background, "_jobs", {})
    monkeypatch.setattr(background, "_finished", deque())
    with pytest.raises(TypeError, match="synchronously"):
        bg_spawn(Mock(), reply=lambda _line: _Awaitable())
    submit.assert_not_called()
    assert background._jobs == {}


def test_async_reply_function_is_refused(monkeypatch):
    submit = Mock()
    monkeypatch.setattr(background._pool, "submit", submit)
    monkeypatch.setattr(background, "_jobs", {})
    monkeypatch.setattr(background, "_finished", deque())

    async def reply(_line):
        return None

    with pytest.raises(TypeError, match="synchronously"):
        bg_spawn(Mock(), reply=reply)
    submit.assert_not_called()


def test_message_limit_counts_utf16_units(telegram, memory):
    telegram.side_effect = [
        response({"is_bot": True, "username": "Geminiforjake_bot"}),
        response({"message_id": 1}),
    ]
    stop = Mock()
    stop.wait.side_effect = [False, False, True]
    messages = iter(["\U0001f600" * 2048, "\U0001f600" * 2049])
    scheduler.run_schedule(5, messages.__next__, scheduler.telegram_sender(), stop=stop)
    sent = [json.loads(call.args[0].data) for call in telegram.call_args_list
            if call.args[0].full_url.endswith("sendMessage")]
    # 2048 code points = 4096 UTF-16 units (허용), 2049 = 4098 units (거부)
    assert sent == [{"chat_id": "123", "text": "\U0001f600" * 2048}]
    history = memory.read_text()
    assert history.count("failed (ValueError)") == 1
    assert history.count("sent ") == 1


def test_worker_can_run_and_stop_a_real_schedule(memory):
    stop = threading.Event()
    sent = []

    def send(text):
        sent.append(text)
        if len(sent) == 2:
            stop.set()

    job_id = bg_spawn(
        lambda: scheduler.run_schedule(0.01, lambda: "ping", send, stop=stop)
    )
    try:
        assert finished(job_id).state == "succeeded"
    finally:
        stop.set()
    assert sent == ["ping", "ping"]
    entries = memory.read_text().splitlines()
    assert len(entries) == 3
    assert entries[-1].endswith(f"[{job_id}] succeeded")
