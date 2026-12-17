"""The origin signature every outbound message carries.

Format, on its own line at the end::

    — <hostname> · <tmux session, else the folder or script that sent it>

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


def origin(fallback: str | None = None) -> str:
    """The signature line, starting with a newline.

    ``fallback`` names the sender when there is no tmux session: the current
    folder by default, or a script path for tools that may run from anywhere.
    """
    session = _tmux_session()
    if not session:
        session = (fallback or os.getcwd()).replace(str(Path.home()), "~", 1)
    return f"\n— {socket.gethostname()} · {session}"


def signed(text: str, fallback: str | None = None) -> str:
    return text + origin(fallback)


def split_text(text: str, room: int) -> list[str]:
    """Split on newlines, then spaces, then hard cuts. Every part fits ``room``."""
    parts = []
    while len(text) > room:
        cut = text.rfind("\n", 0, room)
        if cut <= 0:
            cut = text.rfind(" ", 0, room)
        if cut <= 0:
            cut = room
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
