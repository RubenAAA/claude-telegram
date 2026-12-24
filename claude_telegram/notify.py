"""Notify an active session about owner DMs without claiming or forwarding them."""
import time
from collections.abc import Callable

from .inbox import Inbox
from .trust import is_owner


def pending_owner(inbox: Inbox, owner: str) -> int | None:
    """Ignore group titles, forwarded messages and comments from other sources."""
    for row in reversed(inbox.unclaimed()):
        if row.get("chat_type") == "private" and is_owner(row, owner):
            return row["update_id"]
    return None


def watch(inbox: Inbox, owner: str, active: Callable[[], bool],
          notify: Callable[[], None], interval: float = 2) -> None:
    """A wake-up is a hint. Only a successful claim grants work to a session."""
    notified = None
    while active():
        update = pending_owner(inbox, owner)
        if update is not None and update != notified:
            notify()
            notified = update
        time.sleep(interval)
