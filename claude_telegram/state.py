"""Small state files that survive crashes.

Every file the daemon writes is written to a temp file in the same
directory and renamed over the target, so a crash or a power cut can never
leave a truncated file that the next start would choke on.
"""
from __future__ import annotations

import os
from pathlib import Path


def read(path: Path, default: str = "") -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return default


def read_int(path: Path, default: int = 0) -> int:
    try:
        return int(read(path, str(default)))
    except ValueError:
        return default


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(text)
    os.replace(tmp, path)
