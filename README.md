# claude-telegram

Telegram bridge and origin signature for Claude Code, Codex and Antigravity agents. One home for the
code and the notes, so other projects import it instead of copying it.

## What is inside

`claude_telegram/` is a Python package, standard library only:

- `origin()` / `signed()` - the signature line every outbound message
  carries: `— <host> · <tmux session or folder> · <sender>`. The model never types it.
- `Inbox` - the claim-once file queue that lets any number of agent
  sessions listen to one Telegram group without answering the same message
  twice.
- `TelegramAPI` - minimal Bot API client: send, long-poll, react.
- `format_batch()` - queued messages turned into model-readable text with
  their trust labels (owner instruction or outside request), each
  explanation once per batch.
- `tg-optimizer` CLI - `poll`, `wait`, `take`, `send`, `dm`, `status`.

## How it runs

One daemon owns the Telegram bot, because Telegram allows one `getUpdates`
reader per token. Sessions share its inbox instead of each holding the bot.

```
                    Telegram
                       |
              tg-optimizer poll          <- systemd user service, no model
                       |
                  inbox.jsonl
                       |
   tg-optimizer wait  <- any number of agent sessions
                       |
        tg-optimizer send / dm  -->  Telegram
```

The owner writes in the group or in a DM with the bot; both land in the
inbox. `wait` hands each message to exactly one waiting session, labelled
with who sent it. Sessions answer with `send` (group) or `dm` (owner), and
the signature is appended in code.

## Listening from Claude Code, agy and Codex

Claude Code and Antigravity (`agy`) can run `tg-optimizer wait` in the background. On compatible
Linux installations, an optional Codex watcher queues a fixed notice for
an open thread. The thread runs `tg-optimizer take` to claim pending work
without blocking. All clients use the same lock and cursor for one bot.
A different message can go to a different session.

See [the listener protocol](docs/LISTENERS.md) for setup, isolation,
explicit group pairing and a local verification checklist.

## Why not the MCP connector

The official `telegram@claude-plugins-official` channel plugin is an MCP
server bound to one session. It was part of this setup and was removed: its
instructions and three tool schemas cost roughly 1.2k tokens in every
request of an always-on session, it dies with the session, and its local
signature patch had to be re-applied after every plugin update. What it had
that this does not: permission relay buttons, file sending, message editing.
`docs/ARCHITECTURE.md` has the full comparison.

## Install

For the CLI (console script in `~/.local/bin`):

```sh
uv tool install --editable ~/claude-telegram
```

To import it from a project, install it in that project's environment:

```sh
uv pip install -e ~/claude-telegram    # or: pip install -e ~/claude-telegram
```

Or run the whole machine setup (package, env file, systemd unit) with
`bin/install`. See `docs/OPERATIONS.md`.

Then any project can import it from its own environment:

```python
from claude_telegram import Inbox, format_batch, signed
```

## Tests

```sh
python -m unittest discover -s tests -v
```

The tests run the real CLI against a fake Telegram Bot API on localhost: no
network, no token.

## Docs

- `docs/ARCHITECTURE.md` - how the bridge works, message lifecycle, why not MCP
- `docs/SECURITY.md` - limitations, filesystem reach, OSINT and hardening
- `docs/CONVENTIONS.md` - the "code writes the fixed parts" rule and the signature spec
- `docs/OPERATIONS.md` - install, systemd, troubleshooting
- `docs/OSS-RESEARCH.md` - what exists already and what is worth borrowing

## License

MIT - see `LICENSE`.
