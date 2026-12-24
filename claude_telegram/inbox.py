"""File inbox shared by the poller and any number of waiting sessions.

``poll`` appends one JSON line per Telegram message. A session running
``wait`` locks the claimed file, takes every line past the cursor, advances
the cursor and unlocks. Telegram delivers each message once, and this makes
each message reach exactly one session even when several are listening.

Appends take the same lock as claims, so a reader never sees a half-written
line. A line that is corrupt anyway (disk full, crash mid-append) is
skipped with a warning instead of blocking the queue.
"""
from __future__ import annotations

import fcntl
import json
import os
import sys
from pathlib import Path


class Inbox:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.inbox_path = self.data_dir / "inbox.jsonl"
        self.claimed_path = self.data_dir / "claimed"
        self._seen: tuple[int, int] | None = None
        self._seen_count = 0

    def _ensure_dir(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.data_dir, 0o700)
        except OSError:
            pass  # exotic filesystem; the messages are still not world-readable by intent
        for path in (self.inbox_path, self.claimed_path):
            path.touch(mode=0o600, exist_ok=True)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass

    def _locked_claimed(self):
        self._ensure_dir()
        return self.claimed_path.open("a+")

    def append(self, row: dict) -> None:
        with self._locked_claimed() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.inbox_path.open("a") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    def claim(self, limit: int | None = None, max_chars: int | None = None) -> list[dict]:
        """Rows since the last claim, oldest first. Empty when nothing is waiting.

        At most ``limit`` rows or ``max_chars`` JSON characters, so a backlog
        cannot flood one session in one tool result. The rest waits for the
        next claim. Safe across processes: the whole read-advance runs under
        an exclusive lock on the claimed file.
        """
        with self._locked_claimed() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            lock.seek(0)
            done = int(lock.read().strip() or 0)
            stat = self.inbox_path.stat()
            seen = (stat.st_size, stat.st_mtime_ns)
            if seen == self._seen and done == self._seen_count:
                return []
            lines = self.inbox_path.read_text().splitlines()
            self._seen, self._seen_count = seen, len(lines)
            rows, chars, taken = [], 0, 0
            for line in lines[done:]:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    print("inbox: skipping corrupt line", file=sys.stderr, flush=True)
                    taken += 1
                    continue
                if rows and ((limit and len(rows) >= limit) or (max_chars and chars + len(line) > max_chars)):
                    break
                rows.append(row)
                chars += len(line)
                taken += 1
            if not taken:
                return []
            lock.seek(0)
            lock.truncate()
            lock.write(str(done + taken))
            return rows

    def unclaimed(self) -> list[dict]:
        """Snapshot the pending rows without advancing the shared claim cursor."""
        if not self.claimed_path.exists() or not self.inbox_path.exists():
            return []
        with self.claimed_path.open("r") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)
            lock.seek(0)
            done = int(lock.read().strip() or 0)
            rows = []
            for line in self.inbox_path.read_text().splitlines()[done:]:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
            return rows

    def pending(self) -> int:
        stored = len(self.inbox_path.read_text().splitlines()) if self.inbox_path.exists() else 0
        claimed = int(self.claimed_path.read_text().strip() or 0) if self.claimed_path.exists() else 0
        return max(0, stored - claimed)

    def status(self) -> tuple[int, int]:
        """(messages stored, messages claimed)."""
        stored = len(self.inbox_path.read_text().splitlines()) if self.inbox_path.exists() else 0
        claimed = int(self.claimed_path.read_text().strip() or 0) if self.claimed_path.exists() else 0
        return stored, claimed

    def recent(self, count: int = 200) -> list[dict]:
        """The last stored rows, for dedupe checks. Corrupt lines are ignored."""
        if not self.inbox_path.exists():
            return []
        rows = []
        for line in self.inbox_path.read_text().splitlines()[-count:]:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return rows

    def compact(self) -> bool:
        """Truncate when every stored line has been claimed. False otherwise."""
        with self._locked_claimed() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            lock.seek(0)
            done = int(lock.read().strip() or 0)
            lines = self.inbox_path.read_text().splitlines()
            if done < len(lines):
                return False
            self.inbox_path.write_text("")
            lock.seek(0)
            lock.truncate()
            lock.write("0")
            self._seen = None
            return True
