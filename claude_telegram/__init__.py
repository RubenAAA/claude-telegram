"""Telegram bridge and origin signature for Claude Code and Codex agents.

Public pieces other projects import:

    from claude_telegram import Config, TelegramAPI, Inbox, origin, signed, format_batch

- ``origin`` / ``signed``: append the machine, session and sender signature to a
  message instead of asking the model to write it.
- ``Inbox``: the claim-once file queue shared by the poller and waiting
  sessions.
- ``format_batch`` / ``format_inbound``: turn queued messages into
  model-readable text with their trust labels, one explanation per batch.
"""
from .api import TelegramAPI
from .config import Config, ConfigError, read_env_file
from .inbox import Inbox
from .signature import origin, sender_label, signed, signed_chunks
from .trust import format_batch, format_inbound

__all__ = ["Config", "ConfigError", "Inbox", "TelegramAPI", "format_batch", "format_inbound", "origin",
           "read_env_file", "sender_label", "signed", "signed_chunks"]
