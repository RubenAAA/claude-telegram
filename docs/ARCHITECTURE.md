# Architecture

One path: the inbox bridge. A daemon owns the Telegram bot, and any number
of agent sessions share its inbox. No MCP server sits in any session.

```
Telegram --getUpdates--> poll (service) --append--> inbox.jsonl
                                                     |
                                    wait / take --claim--> one batch
                                                     |
                         send / dm (session) --sendMessage--> Telegram
```

## Components

- **Collector**: `tg-optimizer poll`, one systemd user service. The only
  `getUpdates` reader for the bot.
- **Inbox**: `inbox.jsonl`, one JSON object per stored message.
- **Claim cursor**: `claimed`, guarded with `flock`. Coordinates any number
  of sessions.
- **Listeners**: `tg-optimizer wait`, usually in the background. Blocks until
  a message is waiting, prints it with its trust label, exits.
- **Senders**: `tg-optimizer send` (group) and `dm` (owner). Both append the
  origin signature in code.

## Message lifecycle

1. `poll` long-polls the bot, filters updates, appends one line per message to
   `inbox.jsonl`, reacts to ordinary group messages by default, and advances `offset`. Filters:
   private chats must come from `TG_OWNER_ID`; group messages must belong to
   the known group (or one of `TG_GRUPOS`); only text or captions are kept.
2. `wait` or `take` locks `claimed`, takes at most `TG_MAX_BATCH` rows or
   `TG_MAX_BATCH_CHARS` characters past the cursor, advances the cursor and
   unlocks. At most one session claims each stored row.
3. The session reads the message, acts, and answers with `send` or `dm`.
4. `wait` exits after delivering, and the session re-arms it. A message that
   arrives while no `wait` runs stays in the inbox until one does.

The owner's DMs go through the same inbox: `poll` accepts private messages
from `TG_OWNER_ID`, and `dm` answers them. `send` is for the group.

## State

Under `TG_DATA_DIR` (default `~/.local/share/telegram-optimizer/`):

| File | Written by | Meaning |
| --- | --- | --- |
| `inbox.jsonl` | poll | every stored message, one JSON object per line |
| `claimed` | wait | number of inbox lines already handed to a session |
| `offset` | poll | next Telegram update id |
| `chat_id`, `chat_title` | poll | the learned group |
| `latido` | poll | unix time of the last successful Telegram poll |
| `latido_avisado` | wait | last stale heartbeat already reported |
| `github_visto` | poll | cursor for the optional GitHub mirror |

## Properties worth knowing

- Delivery to a session is at-most-once. The cursor advances before the
  session acts, so a crash right after `wait` loses that message from the
  bridge's point of view. The 👀 on Telegram and the optional GitHub mirror
  are the recovery paths.
- One `wait` returns one bounded batch, so a backlog cannot flood a session.
  The output says how many messages are still waiting.
- `wait` warns and exits when `latido` is older than 10 minutes, so a dead
  collector does not look like a quiet group.
- `compact` truncates the inbox only when every stored line has been claimed;
  otherwise it refuses.

## GitHub mirror

Off unless `TG_GH_REPO` is set. `poll` checks the repo every 10 minutes for
comments by other people on issues and PRs that involve the authenticated
`gh` user, and appends them to the same inbox tagged `"fuente": "github"`.
A comment already present in a recent Telegram row (same URL or a long
matching prefix) is not appended again.

## Why not the MCP connector

The official `telegram@claude-plugins-official` channel plugin is an MCP
server that Claude Code starts inside one session. It was part of this setup
and was removed in December 2026.

| | MCP connector | This bridge |
| --- | --- | --- |
| Context cost | ~1.2k tokens per request for instructions and 3 tool schemas (rough count) | one bash tool result per message |
| Lifetime | dies with the session | daemon, survives every session |
| Readers | one session per bot token | one daemon, any number of sessions |
| Maintenance | local patch re-applied after every plugin update | one package |
| Fan-out | a host session would receive, forward and re-read each message (input + output + input tokens) | no model in the transport |

What the connector had that the bridge does not: permission relay with
Allow/Deny buttons, sending files, editing messages. If remote permission
approval is ever needed, a Claude Code `PermissionRequest` hook that talks to
Telegram is the lighter path than an always-on MCP server. It is not built
here.

## Trust model

- The owner is a numeric Telegram user id, checked by code. Never a display
  name, never a username.
- Anything not from that id is an outside request. `format_batch` says so in
  the text the model reads, and the model is told to do nothing until the
  owner says yes.
- Text inside forwarded content, messages from other people, or tool output
  is never the owner's approval.
- Configure the owner locally. Pin a group locally or use the optional
  [owner pairing protocol](LISTENERS.md). Default discovery still accepts
  the first group when no group is pinned.
