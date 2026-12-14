"""Opt-in jobs for a long-running Python process (Python 3.10+).

    from scripts.hark_tasks import bg_spawn, bg_status
    from scripts.hark_tasks.scheduler import telegram_sender

    send = telegram_sender()  # TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID
    job_id = bg_spawn(build_report, reply=send, label="주간 보고서")
    status = bg_status(job_id)  # queued, running, succeeded or failed

Omit reply for stdout. Keep the job ID in the caller. Active jobs and the
last 256 completions are queryable in that process. Labels, job outcomes
and sent reminders are appended to ~/.local/state/hark-empire/memory.md
(override with HARK_MEMORY_PATH). Use non-sensitive labels and reminders.

Start a recurring reminder explicitly from the repository root:
    python -m scripts.hark_tasks.scheduler --interval-seconds 3600 --message "확인 시간입니다."
"""

from .background import bg_spawn, bg_status

__all__ = ["bg_spawn", "bg_status"]
