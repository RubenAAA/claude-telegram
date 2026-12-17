"""Optional: mirror new GitHub comments into the Telegram inbox.

When Telegram drops a message, or a bot's message never reaches ours, the
GitHub copy of the same conversation still shows up here. Off unless
``TG_GH_REPO`` is set. Needs the ``gh`` CLI, authenticated.
"""
from __future__ import annotations

import calendar
import json
import subprocess
import time
from pathlib import Path

from . import state
from .inbox import Inbox

CHECK_EVERY = 600


def _cursor(state_path: Path) -> dict | None:
    """The saved cursor, or None when missing or unreadable (start fresh)."""
    try:
        seen = json.loads(state.read(state_path))
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(seen, dict) or not isinstance(seen.get("desde"), (int, float)):
        return None
    return {"desde": seen["desde"], "ids": seen.get("ids") or []}


def _gh(*args: str) -> str:
    result = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise RuntimeError(f"gh {' '.join(args[:2])}: {result.stderr.strip()[:200]}")
    return result.stdout


def _already_seen(inbox: Inbox, body: str, url: str) -> bool:
    """Whether a recent Telegram row already carries this GitHub comment.

    Conservative on purpose: the URL counts, and so does a long normalized
    prefix of the body. A short comment ("ok", "+1") would match too much,
    and suppressing a real comment is worse than reading it twice.
    """
    needle = " ".join(body.split()).lower()
    for row in inbox.recent(200):
        if row.get("fuente") == "github":
            continue
        text = row.get("texto") or ""
        if url and url in text:
            return True
        if len(needle) >= 40 and needle[:80] in " ".join(text.split()).lower():
            return True
    return False


def check(repo: str, state_path: Path, inbox: Inbox) -> None:
    """Fetch comments by other people on issues/PRs updated since the last check."""
    started = time.time()
    seen = _cursor(state_path)
    if seen is None:
        state.write(state_path, json.dumps({"desde": started, "ids": []}))
        return
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seen["desde"] - 120))
    me = _gh("api", "user", "--jq", ".login").strip()
    numbers = _gh("api", "-X", "GET", "search/issues", "-f", f"q=repo:{repo} involves:{me} updated:>={since}",
                  "--jq", ".items[].number").split()
    ids = set(seen["ids"])
    for number in numbers:
        comments = json.loads(_gh("api", f"repos/{repo}/issues/{number}/comments?since={since}&per_page=100"))
        for comment in comments:
            author = comment["user"]
            if comment["id"] in ids or author["login"] == me or author.get("type") == "Bot":
                continue
            ids.add(comment["id"])
            body = comment["body"]
            if _already_seen(inbox, body, comment["html_url"]):
                print(f"inbox: github #{number} {author['login']} already on Telegram, not repeated", flush=True)
                continue
            inbox.append({
                "fuente": "github",
                "fecha": calendar.timegm(time.strptime(comment["created_at"], "%Y-%m-%dT%H:%M:%SZ")),
                "de_id": None,
                "de": author["login"],
                "usuario": author["login"],
                "es_bot": False,
                "grupo": f"GitHub {repo}#{number}",
                "texto": body[:3000] + ("\n[…cut, read the rest on GitHub]" if len(body) > 3000 else "")
                         + f"\n{comment['html_url']}",
            })
            print(f"inbox: github #{number} {author['login']}: {body[:60]!r}", flush=True)
    state.write(state_path, json.dumps({"desde": started, "ids": sorted(ids)[-1000:]}))
