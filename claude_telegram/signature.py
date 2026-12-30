"""The origin signature every outbound message carries.

Format, on its own line at the end::

    — <hostname> · <tmux session, else the folder or script that sent it> · <sender>

The dash is U+2014 and the separator is U+00B7 surrounded by spaces.

The model never writes this line. The tool that sends the message appends
it, so a long message split into chunks still names its sender once per
chunk and nobody has to remember the format.
"""
from __future__ import annotations

import os
import socket
import subprocess
from pathlib import Path

MAX_MESSAGE = 4096


def _tmux_session() -> str | None:
    pane = os.environ.get("TMUX_PANE")
    if not pane:
        return None
    try:
        out = subprocess.run(["tmux", "display-message", "-p", "-t", pane, "#S"],
                             capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out or None


def sender_label() -> str:
    """Return a display label, never a credential or a source of authority."""
    override = os.environ.get("TG_SENDER", "").strip().casefold()
    if override in {"agy", "codex", "claude", "automation", "manual"}:
        return override.title()
    # First: agy started from a Claude session inherits CLAUDECODE as well.
    if os.environ.get("ANTIGRAVITY_CONVERSATION_ID"):
        return "Agy"
    if os.environ.get("CLAUDECODE") == "1" or os.environ.get("CLAUDE_CODE_ENTRYPOINT"):
        return "Claude"
    if os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_SESSION_ID"):
        return "Codex"
    if os.environ.get("INVOCATION_ID"):
        return "Automation"
    return "Manual"


def origin(fallback: str | None = None) -> str:
    """The signature line, starting with a newline.

    ``fallback`` names the sender when there is no tmux session: the current
    folder by default, or a script path for tools that may run from anywhere.
    """
    session = _tmux_session()
    if not session:
        session = (fallback or os.getcwd()).replace(str(Path.home()), "~", 1)
    return f"\n— {socket.gethostname()} · {session} · {sender_label()}"


def signed(text: str, fallback: str | None = None) -> str:
    return text + origin(fallback)


def _utf16_len(text: str) -> int:
    """Telegram counts UTF-16 code units, not code points (an emoji is 2)."""
    return len(text.encode("utf-16-le")) // 2


def split_text(text: str, room: int) -> list[str]:
    """Split on newlines, then spaces, then hard cuts. Every part fits ``room``.

    ``room`` is measured in UTF-16 code units, the unit Telegram enforces.
    """
    parts = []
    while _utf16_len(text) > room:
        low, high = 1, len(text)
        while low < high:
            middle = (low + high + 1) // 2
            if _utf16_len(text[:middle]) <= room:
                low = middle
            else:
                high = middle - 1
        cut = text.rfind("\n", 0, low)
        if cut <= 0:
            cut = text.rfind(" ", 0, low)
        if cut <= 0:
            cut = low
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    parts.append(text)
    return parts


def signed_chunks(text: str, limit: int = MAX_MESSAGE, fallback: str | None = None) -> list[str]:
    """Telegram-sized chunks of ``text``, each with the signature appended.

    The signature is reserved before splitting, so no chunk can end up over
    Telegram's limit because of it.
    """
    mark = origin(fallback)
    return [part + mark for part in split_text(text, max(1, limit - len(mark)))]
