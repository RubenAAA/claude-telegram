"""Minimal Telegram Bot API client, standard library only."""
from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

ALLOWED_UPDATES = '["message","edited_message","channel_post","my_chat_member"]'
MAX_MESSAGE = 4096


class TelegramError(RuntimeError):
    """The Bot API answered with an error."""

    def __init__(self, method: str, code: int, description: str, retry_after: int | None = None):
        super().__init__(f"Telegram {method}: {code} {description}")
        self.code = code
        self.retry_after = retry_after


class TelegramAPI:
    def __init__(self, token: str, base: str = "https://api.telegram.org"):
        self.token = token
        self.base = base.rstrip("/")

    def call(self, method: str, http_timeout: int = 70, **params):
        data = urllib.parse.urlencode(params).encode()
        url = f"{self.base}/bot{self.token}/{method}"
        try:
            with urllib.request.urlopen(url, data, timeout=http_timeout) as response:
                body = json.load(response)
        except urllib.error.HTTPError as error:
            try:
                detail = json.loads(error.read().decode())
            except Exception:
                detail = {}
            raise TelegramError(method, error.code, detail.get("description") or str(error.reason),
                                (detail.get("parameters") or {}).get("retry_after")) from error
        if not body.get("ok"):
            raise TelegramError(method, body.get("error_code", 0), body.get("description", "unknown"),
                                (body.get("parameters") or {}).get("retry_after"))
        return body["result"]

    def send_message(self, **params):
        return self.call("sendMessage", **params)

    def get_updates(self, offset: int, timeout: int = 60, allowed_updates: str = ALLOWED_UPDATES):
        return self.call("getUpdates", http_timeout=timeout + 10, offset=offset, timeout=timeout,
                         allowed_updates=allowed_updates)

    def react(self, chat_id, message_id, emoji: str = "👀"):
        return self.call("setMessageReaction", http_timeout=20, chat_id=chat_id, message_id=message_id,
                         reaction=json.dumps([{"type": "emoji", "emoji": emoji}], ensure_ascii=False))

    def send_with_retry(self, attempts: int = 5, **params):
        """Send, retrying only when a retry cannot duplicate the message.

        - Connection never left the machine (DNS, refused): retry.
        - Telegram answered 429 or 5xx: it did not deliver, retry, honoring
          retry_after for 429.
        - Timeout: ambiguous, the message may have arrived. Raise.
        """
        for attempt in range(attempts):
            try:
                return self.send_message(**params)
            except TelegramError as error:
                retryable = error.code == 429 or 500 <= error.code < 600
                if not retryable or attempt == attempts - 1:
                    raise
                delay = error.retry_after or 5 * (attempt + 1)
            except (urllib.error.URLError, TimeoutError) as error:
                if attempt == attempts - 1 or not _never_left(error):
                    raise
                delay = 5 * (attempt + 1)
            time.sleep(delay)


def _never_left(error: Exception) -> bool:
    reason = getattr(error, "reason", None)
    return isinstance(reason, (socket.gaierror, ConnectionRefusedError)) or (
        isinstance(reason, OSError) and reason.errno in (101, 113))
