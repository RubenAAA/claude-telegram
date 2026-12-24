# Operations

## Install the SDK

`/usr/bin/python3` may have no pip, so prefer uv:

```sh
# CLI as an isolated tool; the console script lands in ~/.local/bin
uv tool install --editable ~/claude-telegram

# or, inside a project's venv, to import it there
uv pip install -e ~/claude-telegram
```

Or run `bin/install` (see below) to do the whole machine setup.

Editable is the point of this repo: `tg-optimizer` then always runs the
checkout, so there is one copy of the code.

Other projects import it from their own environment:

```python
from claude_telegram import Inbox, format_inbound, signed
```

If a project runs in a different venv, install it there too
(`pip install -e ~/claude-telegram`), or from the GitHub URL once it is
pushed.

## Install script

`bin/install` does the machine setup in one go:

```sh
bin/install [--start] [--gh-repo OWNER/REPO] [--owner-name NAME] [--firma TEXT]
```

It backs up an old `~/.local/bin/tg-optimizer`, installs the package with uv
tool (or `pip --user`), creates the env file from the example if missing
(mode 600), appends the optional settings when absent, installs the systemd
unit, and stops an old collector before a new one can start. It never reads
or prints the bot token. Without `--start` it leaves the service stopped.

## Bridge setup

1. Create a bot with @BotFather and copy the token.
2. Write the env file:

   ```sh
   mkdir -p ~/.config/telegram-optimizer
   cp examples/env.example ~/.config/telegram-optimizer/env
   chmod 600 ~/.config/telegram-optimizer/env
   $EDITOR ~/.config/telegram-optimizer/env      # TG_TOKEN, TG_OWNER_ID
   ```

3. Run the collector as a user service:

   ```sh
   mkdir -p ~/.config/systemd/user
   cp systemd/tg-optimizer.service ~/.config/systemd/user/
   systemctl --user daemon-reload
   systemctl --user enable --now tg-optimizer
   ```

4. Post a message in the group (or @mention the bot) so `poll` learns the
   chat id. `tg-optimizer status` shows it.
5. In a Claude session, arm a listener in the background:

   ```sh
   tg-optimizer wait
   ```

   It exits when a message arrives, or when the collector looks dead.

Health:

```sh
tg-optimizer status
journalctl --user -u tg-optimizer -f
```

## Several bots on one machine

A bot is a token plus a state directory. Run one instance per bot and keep
them apart:

```
~/.config/telegram-optimizer/optimizer/env     TG_TOKEN, TG_OWNER_ID, TG_CHAT_ID
~/.config/telegram-optimizer/ops/env
~/.local/share/telegram-optimizer/optimizer/   inbox, offset, learned chat
~/.local/share/telegram-optimizer/ops/
```

Point a command or a service at one instance:

```sh
TG_CONFIG=~/.config/telegram-optimizer/ops/env \
TG_DATA_DIR=~/.local/share/telegram-optimizer/ops \
tg-optimizer status
```

or in a unit:

```ini
[Service]
Environment=TG_CONFIG=%h/.config/telegram-optimizer/ops/env
Environment=TG_DATA_DIR=%h/.local/share/telegram-optimizer/ops
ExecStart=%h/.local/bin/tg-optimizer poll
```

Rules:

- One collector per token. Two `poll` processes for one bot answer 409
  Conflict, wherever they run.
- Never share a state directory between bots: inboxes and cursors would mix,
  and a session could claim a message meant for another bot.
- One bot per group, normally. Two bots in one group both store every
  message, so two sessions may answer the same thing.
- A send-only bot (alerts, notifications) needs no `poll` and no inbox: just
  `send`/`dm` with its own `TG_CONFIG`.
- Give each bot a distinct name and `TG_FIRMA`, so the chat shows which one
  wrote.
- A session should have one instance in its environment: the one it answers.

## Updating a shared installation

See [the listener protocol](LISTENERS.md) before enabling a second client.
An editable install picks up the shared code on each new CLI invocation.
Restart each long-lived collector and watcher once after upgrading. Keep
its existing state directory and offsets. Never run two collectors for
one token. Replace a static agent name in `TG_FIRMA` with `{sender}` for
mixed sessions. Existing queued rows without a chat type can still be
claimed manually with `take`.

## Deployed copies

The same pieces can exist outside this repo: an installed CLI, an old copy of the script in `~/.local/bin`, another project's import of the package. This repo is canonical. When a copy disagrees, update the copy from here, not the other way around. Machine-specific values (bot tokens, owner ids, group ids) belong in the env file, never in this repo.

## Migrating from the old standalone script

1. `bin/install` backs up `~/.local/bin/tg-optimizer` and installs the console
   script at the same path.
2. Env file: add `TG_GH_REPO=<owner/repo>` to keep the GitHub mirror (it is
   off unless set), and `TG_OWNER_NAME` / `TG_FIRMA` to keep the pre-migration
   wording. The defaults are generic for sharing.
3. Agent instructions: the wait output changed from "from <name>, verified
   owner" / "github:" to `[OWNER]` / `[UNTRUSTED]` / `[GITHUB]` tags with one
   explanation per batch. Update any CLAUDE.md that quotes the old wording, or
   start from `examples/claude-telegram.md`.
4. Stop the old poller before starting the service, or Telegram answers 409
   Conflict. `bin/install` stops an active `tg-optimizer` service; a manually
   started poller must be killed by hand.
5. State files are the same format; the inbox cursor carries over. On first
   run the state directory is tightened to 700 and new files to 600.

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| Bot silent in a group | Telegram privacy mode hides plain messages. @BotFather `/setprivacy` → Disable, or @mention/reply to the bot, or make it admin. |
| Another bot's messages never arrive | Telegram passes them only when they are a direct reply to one of ours, a `/command@ourbot`, or our bot is a group admin. An @mention in the text is not enough. |
| A message arrived without 👀 | Same privacy/admin cause: Telegram never delivered it to the bot. |
| Inbox file grows forever | Archive it, or run `tg-optimizer compact` once everything is claimed. |
| `409 Conflict` | Two pollers on one bot token. Kill the other process. |
| `wait` says the collector has not reached Telegram | The service is down or cannot reach the network: `systemctl --user status tg-optimizer`. |
| Group messages stopped | The group was migrated to a supergroup. `poll` follows `migrate_to_chat_id`; check `tg-optimizer status`. |
| Signature missing | You are running an old standalone copy without the signature, or an SDK copy older than `signature.py`. |
| Inbox grows but no session reacts | No `wait` armed. Run it in the background. |

## Secrets

The bot token lives only in `~/.config/telegram-optimizer/env`, mode 600,
ignored by this repo. Never paste a token into a doc, a commit or a message.
