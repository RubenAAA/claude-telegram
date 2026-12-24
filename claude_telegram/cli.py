"""tg-optimizer: bridge between a Telegram group and agent sessions.

  tg-optimizer send [--grupo NAME] "text"   post to a group as the bot (default: the first group learned)
  tg-optimizer dm "text"     write to the owner in the private chat with the bot
  tg-optimizer poll          long-poll Telegram, append group messages to the inbox (run as a service)
  tg-optimizer wait          block until an unclaimed message arrives, claim it, print it, exit
  tg-optimizer take          claim one batch without waiting
  tg-optimizer status        show chat, inbox size and claim cursor
  tg-optimizer compact       truncate the inbox once everything is claimed

Runs uninstalled from the repo root too: `python -m claude_telegram status`.
Config: TG_CONFIG (default ~/.config/telegram-optimizer/env). See claude_telegram.config.
Data:   TG_DATA_DIR (default ~/.local/share/telegram-optimizer/).
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time

from . import state
from .api import TelegramAPI
from .config import Config, ConfigError
from .github_mirror import CHECK_EVERY, check as check_github
from .inbox import Inbox
from .routing import Pairing, accepts
from .signature import sender_label, signed_chunks
from .trust import MORE, REARM, format_batch, is_owner

HEARTBEAT_STALE = 600


def send(text: str, grupo: str | None = None) -> None:
    cfg = Config.load()
    chat = cfg.grupos.get(grupo) if grupo else cfg.chat_id()
    if grupo and not chat:
        raise SystemExit(f"unknown group {grupo!r}; known: {', '.join(cfg.grupos)}")
    if cfg.pair_command and (not chat or chat in cfg.excluded):
        raise SystemExit("No eligible group linked for this bot")
    if not chat:
        raise SystemExit("no group chat known yet: post or @mention the bot in the group while `poll` runs")
    header = cfg.firma.replace("{sender}", sender_label())
    _deliver(cfg, chat, f"🤖 {header}:\n{text}")


def dm(text: str) -> None:
    cfg = Config.load()
    _deliver(cfg, cfg.owner_id, text)


def _deliver(cfg: Config, chat: str, text: str) -> None:
    api = TelegramAPI(cfg.token, cfg.api_base)
    for chunk in signed_chunks(text):
        print(f"sent message {api.send_with_retry(chat_id=chat, text=chunk)['message_id']}")


def poll(stop: threading.Event | None = None) -> None:
    """Collect messages until asked to stop (or forever with no stop event)."""
    cfg = Config.load()
    pairing = Pairing(cfg.pair_command, cfg.excluded) if cfg.pair_command else None
    data = cfg.data_dir
    api = TelegramAPI(cfg.token, cfg.api_base)
    inbox = Inbox(data)
    offset_path = data / "offset"
    heartbeat_path, github_state = data / "latido", data / "github_visto"
    offset = state.read_int(offset_path)
    next_github = 0.0
    while stop is None or not stop.is_set():
        if cfg.gh_repo and time.time() >= next_github:
            next_github = time.time() + CHECK_EVERY
            try:
                check_github(cfg.gh_repo, github_state, inbox)
            except Exception as error:
                print(f"github check error: {error}", file=sys.stderr, flush=True)
        try:
            updates = api.get_updates(offset)
        except Exception as error:
            print(f"poll error: {type(error).__name__}", file=sys.stderr, flush=True)
            time.sleep(10)
            continue
        state.write(heartbeat_path, str(int(time.time())))
        for update in updates:
            offset = update["update_id"] + 1
            message = (update.get("message") or update.get("edited_message") or update.get("channel_post")
                       or update.get("my_chat_member") or {})
            chat, sender = message.get("chat", {}), message.get("from", {})
            if not accepts(cfg, update, message, pairing):
                continue
            if not (message.get("text") or message.get("caption")):
                print(f"skipped update {update['update_id']}: no text", flush=True)
                continue
            row = {
                "update_id": update["update_id"],
                "fecha": message.get("date"),
                "de_id": None if any(key in message for key in (
                    "forward_origin", "forward_date", "sender_chat")) else sender.get("id"),
                "chat_type": chat.get("type"),
                "de": " ".join(x for x in (sender.get("first_name"), sender.get("last_name")) if x),
                "usuario": sender.get("username"),
                "es_bot": sender.get("is_bot"),
                "grupo": chat.get("title") or "private chat",
                "texto": message.get("text") or message.get("caption"),
                "message_id": message.get("message_id"),
            }
            inbox.append(row)
            if pairing is None and chat.get("type") != "private" and message.get("message_id"):
                try:
                    api.react(chat["id"], message["message_id"])
                except Exception as error:
                    print(f"reaction failed: {type(error).__name__}",
                          file=sys.stderr, flush=True)
            print(f"stored update {update['update_id']}", flush=True)
        state.write(offset_path, str(offset))


def wait(*, once: bool = False, tool: str = "tg-optimizer", records: bool = False) -> None:
    """Block until messages are waiting, print one bounded batch, return."""
    cfg = Config.load()
    inbox = Inbox(cfg.data_dir)
    heartbeat_path, warned_path = cfg.data_dir / "latido", cfg.data_dir / "latido_avisado"
    while True:
        heartbeat = state.read(heartbeat_path)
        if (not once and heartbeat.isdigit() and time.time() - int(heartbeat) > HEARTBEAT_STALE
                and state.read(warned_path) != heartbeat):
            state.write(warned_path, heartbeat)
            print(f"{tool}: the collector has not reached Telegram since "
                  f"{time.strftime('%H:%M', time.localtime(int(heartbeat)))}. "
                  f"Check `systemctl --user status {tool}` and `journalctl --user -u {tool}`, "
                  f"tell {cfg.owner_name}, then re-arm: run `{tool} wait` in the background.")
            return
        rows = inbox.claim(cfg.max_batch, cfg.max_batch_chars)
        if rows:
            if records:
                for row in rows:
                    tag = "OWNER" if is_owner(row, cfg.owner_id) else "UNTRUSTED"
                    print(f"[{tag}]", json.dumps(row, ensure_ascii=False))
                print(f"Outside requests need owner approval. Use {tool} dm for private replies.")
            else:
                print(format_batch(rows, cfg.owner_id, cfg.owner_name, tool=tool, quiet=cfg.quiet_notes))
            if (pending := inbox.pending()):
                print(MORE.format(count=pending), f"Run {tool} take again.")
            if not once:
                print(REARM.format(tool=tool))
            return
        if once:
            print("No unclaimed messages.")
            return
        time.sleep(3)


def status() -> None:
    cfg = Config.load()
    stored, claimed = Inbox(cfg.data_dir).status()
    heartbeat = state.read(cfg.data_dir / "latido")
    age = f"{int(time.time()) - int(heartbeat)}s ago" if heartbeat.isdigit() else "never"
    github_state = cfg.data_dir / "github_visto"
    github_since = "never"
    if github_state.exists():
        try:
            github_since = time.strftime("%H:%M", time.localtime(json.loads(github_state.read_text())["desde"]))
        except (ValueError, KeyError, TypeError):
            github_since = "unreadable"
    print(f"chat={cfg.chat_id()} inbox={stored} claimed={claimed} "
          f"last_telegram_poll={age} last_github_check={github_since}")


def compact() -> None:
    cfg = Config.load()
    if Inbox(cfg.data_dir).compact():
        print("inbox compacted")
    else:
        raise SystemExit("inbox not fully claimed; re-arm a session and wait first")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tg-optimizer", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    send_p = sub.add_parser("send", help="post to a group as the bot")
    send_p.add_argument("--grupo", help="group name from TG_GRUPOS")
    send_p.add_argument("text", nargs="+", help="message body; the header and signature are added")
    dm_p = sub.add_parser("dm", help="write to the owner in the private chat")
    dm_p.add_argument("text", nargs="+")
    for name, summary in (("poll", "collect messages into the inbox"),
                          ("take", "claim one batch without waiting"),
                          ("wait", "claim one batch and print it"),
                          ("status", "show chat, inbox and cursor"),
                          ("compact", "truncate the inbox once everything is claimed")):
        sub.add_parser(name, help=summary)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "send":
            send(" ".join(args.text), args.grupo)
        elif args.command == "take":
            wait(once=True, records=True)
        elif args.command == "dm":
            dm(" ".join(args.text))
        else:
            {"poll": poll, "wait": wait, "status": status, "compact": compact}[args.command]()
    except ConfigError as error:
        raise SystemExit(str(error)) from None
