"""Run an opt-in recurring Telegram reminder with an append-only local history."""

import argparse
import json
import logging
import os
import re
import threading
from collections.abc import Callable
from http.client import HTTPException
from urllib.request import Request, urlopen

from .memory import append_memory

BOT_USERNAME = "Geminiforjake_bot"
TELEGRAM_MESSAGE_LIMIT = 4096  # Telegram counts UTF-16 code units, not code points.
_log = logging.getLogger(__name__)


class TelegramError(RuntimeError):
    """Safe to report without exposing Telegram's token-bearing URL."""


def _telegram(token: str, method: str, **fields) -> dict:
    try:
        request = Request(
            f"https://api.telegram.org/bot{token}/{method}",
            data=json.dumps(fields).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(request, timeout=10) as response:
            data = json.load(response)
    except (OSError, ValueError, HTTPException) as exc:
        raise TelegramError(f"{method} failed ({type(exc).__name__})") from None
    if (
        not isinstance(data, dict)
        or data.get("ok") is not True
        or not isinstance(data.get("result"), dict)
    ):
        raise TelegramError(f"{method} rejected")
    return data["result"]


def telegram_sender() -> Callable[[str], None]:
    """Read configuration explicitly and verify the sending bot before first use."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise ValueError("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID")
    if re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) is None:
        raise ValueError("Set a valid TELEGRAM_BOT_TOKEN")
    verified = False
    verification_lock = threading.Lock()

    def send(message: str) -> None:
        nonlocal verified
        if not verified:
            with verification_lock:
                if not verified:
                    bot = _telegram(token, "getMe")
                    if (
                        bot.get("is_bot") is not True
                        or str(bot.get("username")).lower() != BOT_USERNAME.lower()
                    ):
                        raise TelegramError(f"Expected @{BOT_USERNAME}")
                    verified = True
        _telegram(token, "sendMessage", chat_id=chat_id, text=message)

    return send


def _message_units(text: str) -> int:
    """Telegram's 4096 limit counts UTF-16 code units, so an emoji takes two."""
    return len(text.encode("utf-16-le")) // 2


def run_schedule(
    interval_seconds: float,
    message: Callable[[], str],
    send: Callable[[str], None],
    *,
    stop: threading.Event | None = None,
) -> None:
    """Wait one interval before each attempt. Slow sends never overlap."""
    if not 0 < interval_seconds <= threading.TIMEOUT_MAX:
        raise ValueError("Invalid interval in seconds")
    stop = stop or threading.Event()
    while not stop.wait(interval_seconds):
        try:
            text = message()
            if (
                not isinstance(text, str)
                or not text.strip()
                or _message_units(text) > TELEGRAM_MESSAGE_LIMIT
            ):
                raise ValueError("Invalid Telegram message")
            send(text)
        except Exception as exc:  # noqa: BLE001 - isolate user callbacks between ticks
            event = f"@{BOT_USERNAME} failed ({type(exc).__name__})"
            _log.warning("%s", event)
        else:
            event = f"@{BOT_USERNAME} sent {text}"
        try:
            append_memory(event)
        except (OSError, ValueError, RuntimeError) as exc:
            # Never repeat a successful send because local storage failed.
            _log.warning("memory.md append failed (%s)", type(exc).__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interval-seconds", type=float, required=True)
    parser.add_argument("--message", required=True)
    args = parser.parse_args()
    try:
        run_schedule(args.interval_seconds, lambda: args.message, telegram_sender())
    except ValueError as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
