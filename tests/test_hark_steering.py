"""Mid-task instructions: a running job keeps accepting messages and reads them between steps."""

import threading
import time

import pytest
from hark_tasks import Inbox, InboxClosed, background, bg_spawn, bg_status, bg_steer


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


def quiet(_line):
    return None


def test_instructions_sent_while_running_reach_the_next_step(memory):
    step_one_done, go_on = threading.Event(), threading.Event()

    def work(inbox):
        seen = [inbox.take()]          # before step 1: nothing yet
        step_one_done.set()
        assert go_on.wait(3)
        seen.append(inbox.take())      # before step 2: what arrived during step 1
        return seen

    replies = []
    job_id = bg_spawn(work, reply=quiet, steerable=True)
    assert step_one_done.wait(3)
    assert bg_steer(job_id, "표는 빼고 요약만", reply=replies.append) == 1
    assert bg_steer(job_id, "  영어로도 한 줄  ") == 2
    go_on.set()
    status = finished(job_id)
    assert status.result == [[], ["표는 빼고 요약만", "영어로도 한 줄"]]
    assert (status.instructions, status.unread_instructions) == (2, 0)
    assert replies == [f"추가 지시를 받았어요. 다음 단계에서 반영할게요. [{job_id}]"]
    log = memory.read_text()
    assert f"추가 지시 [{job_id}]" in log and "표는" not in log  # the text stays private


def test_instructions_can_be_queued_before_the_job_starts(monkeypatch):
    release = threading.Event()
    blocker = background._pool.submit(release.wait, 3)  # keep the job queued
    pool_size = background._pool._max_workers
    blockers = [background._pool.submit(release.wait, 3) for _ in range(pool_size - 1)]
    try:
        job_id = bg_spawn(lambda inbox: inbox.take(), reply=quiet, steerable=True)
        assert bg_status(job_id).state == "queued"
        bg_steer(job_id, "먼저 이것부터")
    finally:
        release.set()
    for future in [blocker, *blockers]:
        future.result(3)
    assert finished(job_id).result == ["먼저 이것부터"]


def test_unread_instructions_are_reported_when_the_job_ends():
    started, release = threading.Event(), threading.Event()

    def work(inbox):
        started.set()
        assert release.wait(3)
        return "done"

    job_id = bg_spawn(work, reply=quiet, steerable=True)
    assert started.wait(3)
    bg_steer(job_id, "늦게 온 지시")
    release.set()
    status = finished(job_id)
    assert (status.instructions, status.unread_instructions) == (1, 1)
    with pytest.raises(InboxClosed):
        bg_steer(job_id, "끝난 뒤 지시")


def test_wait_blocks_for_the_next_instruction():
    got = []

    def work(inbox):
        got.extend(inbox.wait(timeout=3))
        return len(got)

    job_id = bg_spawn(work, reply=quiet, steerable=True)
    time.sleep(0.05)
    bg_steer(job_id, "계속")
    assert finished(job_id).result == 1 and got == ["계속"]


@pytest.mark.parametrize("text", ["", "   ", None, 7, "x" * 4001])
def test_bad_instructions_are_refused(text):
    release = threading.Event()
    job_id = bg_spawn(lambda inbox: release.wait(3), reply=quiet, steerable=True)
    try:
        with pytest.raises(ValueError):
            bg_steer(job_id, text)
        assert bg_status(job_id).instructions == 0
    finally:
        release.set()
    finished(job_id)


def test_jobs_that_do_not_take_instructions_and_unknown_jobs():
    release = threading.Event()
    job_id = bg_spawn(lambda: release.wait(3), reply=quiet)
    try:
        with pytest.raises(ValueError, match="does not take instructions"):
            bg_steer(job_id, "지시")
    finally:
        release.set()
    assert finished(job_id).state == "succeeded"
    with pytest.raises(KeyError):
        bg_steer("no-such-job", "지시")


def test_queue_is_bounded_and_failed_jobs_still_report_unread():
    started, release = threading.Event(), threading.Event()

    def work(inbox):
        started.set()
        assert release.wait(3)
        raise RuntimeError("boom")

    job_id = bg_spawn(work, reply=quiet, steerable=True)
    assert started.wait(3)
    for i in range(background._MAX_INSTRUCTIONS):
        bg_steer(job_id, f"지시 {i}")
    with pytest.raises(RuntimeError, match="queue full"):
        bg_steer(job_id, "하나 더")
    release.set()
    status = finished(job_id)
    assert status.state == "failed" and status.error == "RuntimeError"
    assert status.unread_instructions == background._MAX_INSTRUCTIONS


def test_inbox_is_thread_safe_under_concurrent_senders():
    inbox = Inbox(limit=10_000)
    senders = [threading.Thread(target=lambda n=n: [inbox.put(f"{n}-{i}") for i in range(200)])
               for n in range(8)]
    for thread in senders:
        thread.start()
    received = []
    while any(t.is_alive() for t in senders) or len(inbox):
        received += inbox.take()
    for thread in senders:
        thread.join()
    received += inbox.take()
    assert len(received) == 1600 and len(set(received)) == 1600
    for n in range(8):  # each sender's messages keep their order
        mine = [int(m.split("-")[1]) for m in received if m.startswith(f"{n}-")]
        assert mine == sorted(mine)


def test_old_style_jobs_are_unchanged():
    job_id = bg_spawn(lambda: 42, reply=quiet)
    status = finished(job_id)
    assert (status.result, status.instructions, status.unread_instructions) == (42, 0, 0)
