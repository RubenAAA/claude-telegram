"""Optional owner-controlled group binding for isolated bot instances."""
from dataclasses import dataclass

from . import state
from .config import Config


@dataclass(frozen=True)
class Pairing:
    """Accept owner DMs and one group explicitly linked by an original owner message."""

    command: str
    excluded: tuple[str, ...] = ()

    def accepts(self, cfg: Config, update: dict, message: dict) -> bool:
        if not ("message" in update or "edited_message" in update):
            return False
        chat = message.get("chat", {})
        cid = str(chat.get("id"))
        owner = str(message.get("from", {}).get("id")) == cfg.owner_id and not message.get("sender_chat")
        if chat.get("type") == "private":
            return owner and cid == cfg.owner_id
        if chat.get("type") not in ("group", "supergroup") or not cid.startswith("-") or cid in self.excluded:
            return False
        group = cfg.chat_id()
        if self.command and (message.get("text") or "").strip().casefold() == self.command.casefold():
            if (owner and not group and "message" in update and "forward_origin" not in message
                    and "forward_date" not in message):
                state.write(cfg.data_dir / "chat_id", cid)
            return False
        return cid == group


def accepts(cfg: Config, update: dict, message: dict, pairing: Pairing | None) -> bool:
    """Apply the instance's group policy before updating its learned chat."""
    if pairing is not None:
        return pairing.accepts(cfg, update, message)
    chat = message.get("chat", {})
    cid = str(chat.get("id"))
    if chat.get("type") == "private":
        return cid == cfg.owner_id and str(message.get("from", {}).get("id")) == cfg.owner_id
    if chat.get("type") not in ("group", "supergroup", "channel") or not cid.startswith("-"):
        return False
    known = cfg.chat_id()
    if not known:
        state.write(cfg.data_dir / "chat_id", cid)
        state.write(cfg.data_dir / "chat_title", chat.get("title") or "")
        known = cid
    if message.get("migrate_to_chat_id"):
        if cid == known:
            state.write(cfg.data_dir / "chat_id", str(message["migrate_to_chat_id"]))
        return False
    return cid == known or cid in cfg.grupos.values()
