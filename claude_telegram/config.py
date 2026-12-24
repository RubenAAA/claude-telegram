"""Settings for the Telegram agent bridge.

Values come from an env file, by default the one the standalone
tg-optimizer always used: ``~/.config/telegram-optimizer/env``.

Two environment variables locate things and can override the defaults:

    TG_CONFIG=/path/to/env      another env file
    TG_DATA_DIR=/path/to/dir    state directory (inbox, offset, learned chat)

Keys in the env file:

    TG_TOKEN           bot token from @BotFather (required)
    TG_OWNER_ID        numeric Telegram user id of the owner (required)
    TG_CHAT_ID         group chat id (optional; poll learns it)
    TG_GRUPOS          extra groups as name=id,name=id
    TG_PAIR_COMMAND    opt in to owner pairing, e.g. /link@example_bot
    TG_EXCLUDED        comma-separated group ids to reject during pairing
    TG_FIRMA           group header, optionally containing {sender}
    TG_OWNER_NAME      how the owner is called in messages to the model
    TG_GH_REPO         optional owner/repo whose comments mirror into the inbox
    TG_API_BASE        Bot API base URL (default https://api.telegram.org)
    TG_MAX_BATCH       max messages handed to one session per wait (default 20)
    TG_MAX_BATCH_CHARS max JSON characters per wait batch (default 20000)
    TG_QUIET_NOTES     "1" drops the per-batch explanation lines
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import state

DEFAULT_CONF = Path.home() / ".config" / "telegram-optimizer" / "env"
DEFAULT_DATA = Path.home() / ".local" / "share" / "telegram-optimizer"
DEFAULT_API = "https://api.telegram.org"


class ConfigError(RuntimeError):
    """A required setting is missing or unreadable."""


def read_env_file(path: Path) -> dict[str, str]:
    """``KEY=value`` lines; comments and blanks ignored. A missing file reads as empty."""
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return {}
    values = {}
    for line in lines:
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def _number(values: dict[str, str], key: str, default: int) -> int:
    try:
        return int(values.get(key, default))
    except ValueError:
        raise ConfigError(f"{key} must be a number, got {values[key]!r}") from None


@dataclass(frozen=True)
class Config:
    token: str
    owner_id: str
    firma: str
    owner_name: str
    grupos: dict[str, str]
    api_base: str
    gh_repo: str | None
    chat_id_env: str | None
    max_batch: int
    max_batch_chars: int
    quiet_notes: bool
    conf_path: Path
    data_dir: Path
    pair_command: str | None = None
    excluded: tuple[str, ...] = ()

    @classmethod
    def load(cls, environ: dict[str, str] | None = None) -> "Config":
        environ = os.environ if environ is None else environ
        conf_path = Path(environ.get("TG_CONFIG") or DEFAULT_CONF).expanduser()
        data_dir = Path(environ.get("TG_DATA_DIR") or DEFAULT_DATA).expanduser()
        values = read_env_file(conf_path)
        token, owner = values.get("TG_TOKEN"), values.get("TG_OWNER_ID")
        if not token:
            raise ConfigError(f"TG_TOKEN is not set in {conf_path}")
        if not owner:
            raise ConfigError(f"TG_OWNER_ID is not set in {conf_path}")
        grupos = [part.split("=", 1) for part in values.get("TG_GRUPOS", "").split(",") if "=" in part]
        command = values.get("TG_PAIR_COMMAND")
        if command is not None and (not command.startswith("/") or "@" not in command or grupos):
            raise ConfigError("TG_PAIR_COMMAND requires /command@bot and no TG_GRUPOS")
        excluded = tuple(x.strip() for x in values.get("TG_EXCLUDED", "").split(",") if x.strip())
        return cls(
            token=token,
            owner_id=owner,
            firma=values.get("TG_FIRMA", "{sender} agent"),
            owner_name=values.get("TG_OWNER_NAME", "the owner"),
            grupos={name.strip(): chat.strip() for name, chat in grupos},
            api_base=(values.get("TG_API_BASE") or DEFAULT_API).rstrip("/"),
            gh_repo=values.get("TG_GH_REPO") or None,
            chat_id_env=values.get("TG_CHAT_ID"),
            max_batch=_number(values, "TG_MAX_BATCH", 20),
            max_batch_chars=_number(values, "TG_MAX_BATCH_CHARS", 20000),
            quiet_notes=values.get("TG_QUIET_NOTES") == "1",
            conf_path=conf_path,
            data_dir=data_dir,
            pair_command=command,
            excluded=excluded,
        )

    def chat_id(self) -> str | None:
        """Configured group id, else the one poll learned from the first message."""
        if self.chat_id_env:
            return self.chat_id_env
        return state.read(self.data_dir / "chat_id") or None
