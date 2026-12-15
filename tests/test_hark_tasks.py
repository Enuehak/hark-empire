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


def test_custom_awaitable_runs_to_completion_despite_logging_error(monkeypatch):
    class Answer:
        def __await__(self):
            yield from ()
            return 42

    monkeypatch.setattr(background, "append_memory", Mock(side_effect=TypeError("disk")))
    status = finished(bg_spawn(Answer))
    assert status.state == "succeeded" and status.result == 42
    assert status.memory_error == "TypeError"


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
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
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


# ───────────── 보완 테스트 (T1 검증·보완) — 스레드를 시작하지 않는 경계 위주 ─────────────
def test_t1x_unknown_job_id_raises_key_error():
    with pytest.raises(KeyError):
        bg_status("does-not-exist")


@pytest.mark.parametrize("bad", [None, 5, "text", [], {}])
def test_t1x_spawn_rejects_non_callable_work(bad):
    with pytest.raises(TypeError, match="callable"):
        bg_spawn(bad, reply=Mock())


@pytest.mark.parametrize("label", [None, 5, b"bytes", ["x"]])
def test_t1x_spawn_rejects_non_string_label(label):
    reply = Mock()
    with pytest.raises(TypeError, match="label"):
        bg_spawn(lambda: 1, reply=reply, label=label)
    reply.assert_not_called()


def test_t1x_full_queue_refuses_before_replying(monkeypatch):
    monkeypatch.setattr(background, "_MAX_PENDING", 0)
    reply, submit = Mock(), Mock()
    monkeypatch.setattr(background._pool, "submit", submit)
    with pytest.raises(RuntimeError, match="queue full"):
        bg_spawn(lambda: 1, reply=reply)
    reply.assert_not_called()
    submit.assert_not_called()


def test_t1x_async_reply_is_rejected_and_job_removed(monkeypatch):
    submit = Mock()
    monkeypatch.setattr(background._pool, "submit", submit)
    seen = []

    async def reply(line):
        seen.append(line)

    before = set(background._jobs)
    with pytest.raises(TypeError, match="synchronously"):
        bg_spawn(lambda: 1, reply=reply)
    submit.assert_not_called()
    assert len(seen) == 0  # 코루틴은 닫혔고 실행되지 않았다
    assert set(background._jobs) == before  # 접수 기록(queued)이 남지 않는다


def test_t1x_memory_collapses_newlines_and_adds_one_entry_per_event(memory):
    append_memory("첫 줄\n둘째 줄\r\n셋째 줄")
    append_memory("  다음  ")
    lines = memory.read_text().splitlines()
    assert len(lines) == 2
    assert lines[0].endswith(" 첫 줄 둘째 줄 셋째 줄") and lines[1].endswith(" 다음")
    assert all(line.startswith("- 20") for line in lines)


def test_t1x_memory_does_not_add_blank_line_after_trailing_newline(memory):
    memory.parent.mkdir(parents=True)
    memory.write_bytes("# 기록\n".encode())
    append_memory("event")
    text = memory.read_text()
    assert text.startswith("# 기록\n- 20") and "\n\n" not in text


def test_t1x_memory_creates_private_state_directory(memory):
    import os
    import stat

    append_memory("event")
    assert stat.S_IMODE(os.stat(memory).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(memory.parent).st_mode) == 0o700


def test_t1x_memory_path_expands_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("HARK_MEMORY_PATH", "~/mem/notes.md")
    append_memory("event")
    assert (tmp_path / "mem/notes.md").read_text().endswith(" event\n")


@pytest.mark.parametrize("payload", [b"[]", b'{"ok": false}', b'{"ok": true}',
                                     b'{"ok": true, "result": []}', b'{"ok": "true", "result": {}}'])
def test_t1x_telegram_rejects_unexpected_shapes(telegram, payload):
    telegram.return_value = io.BytesIO(payload)
    with pytest.raises(scheduler.TelegramError, match="rejected"):
        scheduler.telegram_sender()("hello")


def test_t1x_telegram_invalid_json_and_os_errors_hide_the_token(telegram):
    for failure in (io.BytesIO(b"not json"), ConnectionResetError("test-token")):
        telegram.reset_mock()
        telegram.side_effect = [failure]
        with pytest.raises(scheduler.TelegramError) as caught:
            scheduler.telegram_sender()("hello")
        assert "test-token" not in str(caught.value)
        assert caught.value.__cause__ is None


@pytest.mark.parametrize("bot", [{"is_bot": False, "username": "Geminiforjake_bot"}, {"is_bot": True},
                                 {"is_bot": "yes", "username": "Geminiforjake_bot"}])
def test_t1x_wrong_bot_identity_is_refused(telegram, bot):
    telegram.return_value = response(bot)
    with pytest.raises(scheduler.TelegramError):
        scheduler.telegram_sender()("hello")
    assert telegram.call_count == 1


def test_t1x_bot_username_check_is_case_insensitive(telegram):
    telegram.side_effect = [response({"is_bot": True, "username": "GEMINIFORJAKE_BOT"}), response({})]
    scheduler.telegram_sender()("hello")
    assert telegram.call_count == 2


def test_t1x_sender_verifies_bot_only_once(telegram):
    telegram.side_effect = [response({"is_bot": True, "username": "Geminiforjake_bot"}),
                            response({}), response({}), response({})]
    send = scheduler.telegram_sender()
    for text in ("a", "b", "c"):
        send(text)
    methods = [call.args[0].full_url.rsplit("/", 1)[1] for call in telegram.call_args_list]
    assert methods == ["getMe", "sendMessage", "sendMessage", "sendMessage"]


@pytest.mark.parametrize("token, chat", [("", "1"), ("  ", "1"), ("t", ""), ("t", "  ")])
def test_t1x_blank_configuration_is_refused(monkeypatch, telegram, token, chat):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", token)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", chat)
    with pytest.raises(ValueError, match="TELEGRAM"):
        scheduler.telegram_sender()
    telegram.assert_not_called()


@pytest.mark.parametrize("text", ["", "   \n", None, 5, "x" * 4097])
def test_t1x_invalid_message_is_never_sent_and_next_tick_runs(memory, text):
    send = Mock()
    stop = Mock()
    stop.wait.side_effect = [False, False, True]
    messages = iter([text, "정상"])
    scheduler.run_schedule(60, messages.__next__, send, stop=stop)
    send.assert_called_once_with("정상")
    lines = memory.read_text().splitlines()
    assert lines[0].endswith("failed (ValueError)") and lines[1].endswith("sent 정상")


def test_t1x_message_of_exactly_4096_characters_is_sent(memory):
    send = Mock()
    stop = Mock()
    stop.wait.side_effect = [False, True]
    scheduler.run_schedule(60, lambda: "x" * 4096, send, stop=stop)
    send.assert_called_once()


def test_t1x_message_callback_error_is_isolated(memory, caplog):
    send = Mock()
    stop = Mock()
    stop.wait.side_effect = [False, False, True]
    calls = iter([RuntimeError("boom"), "복구"])

    def message():
        value = next(calls)
        if isinstance(value, Exception):
            raise value
        return value

    scheduler.run_schedule(60, message, send, stop=stop)
    send.assert_called_once_with("복구")
    assert "boom" not in memory.read_text() + caplog.text


def test_t1x_interval_above_threading_limit_is_rejected():
    import threading

    with pytest.raises(ValueError):
        scheduler.run_schedule(threading.TIMEOUT_MAX * 2, lambda: "x", Mock())
    stop = threading.Event()
    stop.set()
    scheduler.run_schedule(threading.TIMEOUT_MAX, lambda: "x", Mock(), stop=stop)


def test_t1x_main_wires_arguments_and_handles_interrupt(monkeypatch):
    sender = Mock()
    monkeypatch.setattr(scheduler, "telegram_sender", lambda: sender)
    calls = []

    def fake_run(interval, message, send, **kw):
        calls.append((interval, message(), send))
        raise KeyboardInterrupt

    monkeypatch.setattr(scheduler, "run_schedule", fake_run)
    monkeypatch.setattr("sys.argv", ["scheduler", "--interval-seconds", "30", "--message", "안녕"])
    assert scheduler.main() is None
    assert calls == [(30.0, "안녕", sender)]


def test_t1x_main_reports_bad_configuration_as_usage_error(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.setattr("sys.argv", ["scheduler", "--interval-seconds", "30", "--message", "x"])
    with pytest.raises(SystemExit) as exc:
        scheduler.main()
    assert exc.value.code == 2


def test_t1x_main_requires_both_arguments(monkeypatch):
    monkeypatch.setattr("sys.argv", ["scheduler", "--interval-seconds", "30"])
    with pytest.raises(SystemExit) as exc:
        scheduler.main()
    assert exc.value.code == 2


# ───────────── ReminderQueue 경계 테스트 (T1) ─────────────
def test_reminder_queue_due_boundary_is_inclusive_and_ordered():
    from hark_tasks.reminder_queue import ReminderQueue

    queue = ReminderQueue()
    queue.push("늦은 것", 30.0)
    queue.push("같은 시각 먼저", 10.0)
    queue.push("같은 시각 나중", 10.0)
    assert queue.peek() == (10.0, "같은 시각 먼저")
    assert queue.pop_due(9.999) == []
    assert queue.pop_due(10.0) == ["같은 시각 먼저", "같은 시각 나중"]
    assert len(queue) == 1
    assert queue.pop_due(30.0) == ["늦은 것"]
    assert queue.peek() is None and queue.pop_due(1e9) == []


def test_reminder_queue_capacity_boundary_and_cancel_frees_a_slot():
    from hark_tasks.reminder_queue import ReminderQueue

    queue = ReminderQueue(capacity=2)
    first = queue.push("하나", 1.0)
    queue.push("둘", 2.0)
    with pytest.raises(RuntimeError, match="full"):
        queue.push("셋", 3.0)
    assert queue.cancel(first) is True
    assert queue.cancel(first) is False
    assert queue.cancel(9999) is False
    queue.push("셋", 3.0)
    assert queue.pop_due(3.0) == ["둘", "셋"]


@pytest.mark.parametrize("capacity", [0, -1, 1.5, "2", True, None])
def test_reminder_queue_rejects_invalid_capacity(capacity):
    from hark_tasks.reminder_queue import ReminderQueue

    with pytest.raises(ValueError, match="capacity"):
        ReminderQueue(capacity=capacity)


@pytest.mark.parametrize(
    "text,due_at",
    [("", 1.0), ("   ", 1.0), (None, 1.0), (5, 1.0),
     ("x", float("nan")), ("x", float("inf")), ("x", "1"), ("x", True), ("x", None)],
)
def test_reminder_queue_rejects_invalid_reminders_without_queueing(text, due_at):
    from hark_tasks.reminder_queue import ReminderQueue

    queue = ReminderQueue()
    with pytest.raises(ValueError):
        queue.push(text, due_at)
    assert len(queue) == 0 and queue.peek() is None


@pytest.mark.parametrize("now", [float("nan"), float("inf"), "10", True, None])
def test_reminder_queue_pop_due_rejects_invalid_now(now):
    from hark_tasks.reminder_queue import ReminderQueue

    queue = ReminderQueue()
    queue.push("유지", 1.0)
    with pytest.raises(ValueError, match="now"):
        queue.pop_due(now)
    assert len(queue) == 1

# --- timefmt (pure duration/deadline formatting) ---
from datetime import UTC, datetime, timedelta

from hark_tasks.timefmt import format_deadline, format_duration


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, "0초"),
        (0.9, "0초"),
        (45, "45초"),
        (60, "1분"),
        (125, "2분 5초"),
        (3600, "1시간"),
        (3725, "1시간 2분 5초"),
        (90061, "1일 1시간 1분 1초"),
        (172800, "2일"),
    ],
)
def test_format_duration_units(seconds, expected):
    assert format_duration(seconds) == expected


@pytest.mark.parametrize("bad", [-1, float("inf"), float("nan")])
def test_format_duration_rejects_negative_and_non_finite(bad):
    with pytest.raises(ValueError):
        format_duration(bad)


@pytest.mark.parametrize("bad", ["60", None, True, [60]])
def test_format_duration_rejects_non_numbers(bad):
    with pytest.raises(TypeError):
        format_duration(bad)


def test_format_deadline_before_at_and_after():
    now = datetime(2026, 12, 15, 18, 0, tzinfo=UTC)
    assert format_deadline(now + timedelta(days=2, hours=3), now) == "남은 시간: 2일 3시간"
    assert format_deadline(now, now) == "지금 마감"
    assert format_deadline(now - timedelta(minutes=90), now) == "마감 지남: 1시간 30분 초과"


def test_format_deadline_naive_pair_and_mismatch():
    now = datetime(2026, 12, 15, 18, 0)
    assert format_deadline(now + timedelta(seconds=30), now) == "남은 시간: 30초"
    aware = now.replace(tzinfo=UTC)
    with pytest.raises(ValueError):
        format_deadline(aware, now)
    with pytest.raises(TypeError):
        format_deadline("2026-12-15", now)


def test_format_duration_just_below_each_unit_boundary():
    assert format_duration(-0.0) == "0초"
    assert format_duration(59.999) == "59초"
    assert format_duration(3599) == "59분 59초"
    assert format_duration(86399) == "23시간 59분 59초"


def test_format_deadline_subsecond_gap_truncates_to_zero():
    now = datetime(2026, 12, 15, 18, 0, tzinfo=UTC)
    assert format_deadline(now + timedelta(milliseconds=500), now) == "남은 시간: 0초"
    assert format_deadline(now - timedelta(milliseconds=500), now) == "마감 지남: 0초 초과"


def test_reminder_queue_ids_are_never_reused_after_pop_or_cancel():
    from hark_tasks.reminder_queue import ReminderQueue

    queue = ReminderQueue(capacity=2)
    first = queue.push("하나", 1.0)
    second = queue.push("둘", 2.0)
    assert queue.pop_due(1.0) == ["하나"]
    assert queue.cancel(second) is True
    third = queue.push("셋", 3.0)
    assert third > second > first
    assert queue.cancel(first) is False


def test_reminder_queue_peek_is_idempotent_and_preserves_text():
    from hark_tasks.reminder_queue import ReminderQueue

    queue = ReminderQueue()
    queue.push("  앞뒤 공백  ", 0.0)
    queue.push("과거", -5)
    assert queue.peek() == (-5.0, "과거")
    assert queue.peek() == (-5.0, "과거")
    assert len(queue) == 2
    assert queue.pop_due(0) == ["과거", "  앞뒤 공백  "]

# --- intervals (pure interval parsing / fixed-grid schedule math) ---
from hark_tasks.intervals import missed_runs, next_run_after, parse_interval


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("90s", timedelta(seconds=90)),
        ("1h30m", timedelta(hours=1, minutes=30)),
        ("1시간 30분", timedelta(hours=1, minutes=30)),
        ("2일, 3시간", timedelta(days=2, hours=3)),
        ("1.5h", timedelta(minutes=90)),
        ("0.1h", timedelta(minutes=6)),
        (".5s", timedelta(milliseconds=500)),
        ("500ms", timedelta(milliseconds=500)),
        ("2 Days 1 Hour", timedelta(days=2, hours=1)),
        ("45초", timedelta(seconds=45)),
    ],
)
def test_parse_interval_compound_english_and_korean(text, expected):
    assert parse_interval(text) == expected


@pytest.mark.parametrize(
    "bad", ["", "  ", "90", "-5m", "0s", "0h0m", "1h 2h", "1시간 30min 2h", "1x", "h", "1h junk", "1.2.3h", "1h,", ",1h"]
)
def test_parse_interval_rejects_invalid_text(bad):
    with pytest.raises(ValueError):
        parse_interval(bad)


@pytest.mark.parametrize("bad", [90, None, True, timedelta(hours=1)])
def test_parse_interval_rejects_non_strings(bad):
    with pytest.raises(TypeError):
        parse_interval(bad)


def test_next_run_after_is_strict_and_never_drifts():
    anchor = datetime(2026, 12, 15, 18, 0, tzinfo=UTC)
    interval = timedelta(minutes=30)
    assert next_run_after(anchor, interval, anchor - timedelta(hours=2)) == anchor
    assert next_run_after(anchor, interval, anchor) == anchor + interval
    late = anchor + timedelta(hours=5, minutes=7)
    assert next_run_after(anchor, interval, late) == anchor + timedelta(hours=5, minutes=30)


def test_missed_runs_counts_grid_times_at_or_before_now():
    anchor = datetime(2026, 12, 15, 18, 0, tzinfo=UTC)
    interval = timedelta(minutes=30)
    assert missed_runs(anchor, interval, anchor - timedelta(seconds=1)) == 0
    assert missed_runs(anchor, interval, anchor) == 1
    assert missed_runs(anchor, interval, anchor + timedelta(hours=2, minutes=29)) == 5


def test_grid_helpers_reject_bad_interval_and_mixed_awareness():
    anchor = datetime(2026, 12, 15, 18, 0, tzinfo=UTC)
    with pytest.raises(ValueError):
        next_run_after(anchor, timedelta(0), anchor)
    with pytest.raises(ValueError):
        missed_runs(anchor, timedelta(minutes=-1), anchor)
    with pytest.raises(TypeError):
        next_run_after(anchor, 1800, anchor)
    with pytest.raises(ValueError):
        next_run_after(anchor, timedelta(minutes=30), anchor.replace(tzinfo=None))
    with pytest.raises(TypeError):
        missed_runs("2026-12-15", timedelta(minutes=30), anchor)


# --- telegram_text (pure splitting of long reminders) ---
from hark_tasks.telegram_text import split_telegram_message


def test_split_telegram_message_short_and_empty_text():
    assert split_telegram_message("") == []
    assert split_telegram_message("확인 시간입니다.") == ["확인 시간입니다."]
    assert split_telegram_message("x" * 4096) == ["x" * 4096]


def test_split_telegram_message_hard_split_is_lossless_and_within_limit():
    text = "가나다라마바사아자차카타파하" * 3
    pieces = split_telegram_message(text, limit=10)
    assert "".join(pieces) == text
    assert all(0 < len(piece) <= 10 for piece in pieces)
    assert len(pieces) == 5


def test_split_telegram_message_prefers_whitespace_break():
    text = "aaaa bbbb\ncccc dddd eeee"
    assert split_telegram_message(text, limit=12) == [
        "aaaa bbbb\n",
        "cccc dddd ",
        "eeee",
    ]


def test_split_telegram_message_counts_emoji_as_two_utf16_units():
    assert split_telegram_message("🐰" * 5, limit=4) == ["🐰🐰", "🐰🐰", "🐰"]
    with pytest.raises(ValueError):
        split_telegram_message("🐰", limit=1)


def test_split_telegram_message_rejects_bad_inputs():
    for bad_text in (None, 123, ["확인"]):
        with pytest.raises(TypeError):
            split_telegram_message(bad_text)
    for bad_limit in (True, "4096", 4.5):
        with pytest.raises(TypeError):
            split_telegram_message("확인", limit=bad_limit)
    for bad_limit in (0, -1):
        with pytest.raises(ValueError):
            split_telegram_message("확인", limit=bad_limit)
