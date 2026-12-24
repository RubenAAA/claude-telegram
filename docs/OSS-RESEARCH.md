# OSS research: Claude and Telegram

What already exists, checked December 2026, and what is worth borrowing.
Stars and features move; treat the descriptions as a snapshot.

## Official pieces

| Project | What it is |
| --- | --- |
| [anthropics/claude-plugins-official](https://github.com/anthropics/claude-plugins-official) `external_plugins/telegram` | The Telegram channel plugin: MCP server, `reply`/`react`/`edit_message`, pairing and allowlists, permission relay. Used here once, then dropped for its context cost (see `ARCHITECTURE.md`). |
| [Remote Control](https://code.claude.com/docs/en/remote-control) | Anthropic's own way to drive a local Claude Code session from claude.ai/code or the mobile app. Not Telegram, needs a subscription, and refuses gateways/proxies. The zero-maintenance option where it fits. |
| [Channels docs](https://code.claude.com/docs/en/channels) | How channels work, and the `--channels` allowlist. |

## The ecosystem around the official channel

Most active projects are forks or routers on top of the official plugin:

| Project | Idea |
| --- | --- |
| [emoicu/claude-telegram](https://github.com/emoicu/claude-telegram) | Fork of the official plugin: live status, Stop button, permission and question prompts as buttons, forum topic per session, a multi-session router. |
| [kusumachan/claude-telegram-plugin](https://github.com/kusumachan/claude-telegram-plugin) | A `hub.ts` that is the only `getUpdates` reader, many sessions per bot, an inbox mode driven by hooks, `ask_owner`. |
| [rennf93/cc-tg-hub](https://github.com/rennf93/cc-tg-hub) | Broker plus one MCP per session over a unix socket; topics are sessions. |
| [megadoomer-io/incoming-transmission](https://github.com/megadoomer-io/incoming-transmission) | One router daemon owns Telegram, routes by forum topic to per-session `inbox.jsonl`, nudges the session; context gauge and auto-compaction. |
| [qwwiwi/dashi-plugin-claude-code](https://github.com/qwwiwi/dashi-plugin-claude-code) | Multichat router across per-chat tmux sessions, file inbox/outbox. |

## Standalone remote-control bots

| Project | Idea |
| --- | --- |
| [kcisoul/remotecode](https://github.com/kcisoul/remotecode) | Control Claude Code over Telegram, inherits host permission rules, Allow/Deny buttons, session takeover, long polling only. |
| [overwirehq/claude-code-telegram](https://github.com/overwirehq/claude-code-telegram) | The big Python bot: conversational agent, session persistence, auth, sandboxing, voice, webhooks. |
| [dev-aly3n/aipager](https://github.com/dev-aly3n/aipager) | Runs the real terminal session in dtach, hooks feed a daemon that edits one live card; team roles in a group. |
| [rsprowler/claude-code-telegram-bridge](https://github.com/rsprowler/claude-code-telegram-bridge) | Agent SDK sessions with a policy layer, approve/deny, `ask_owner`. |
| [kokhp/claude-tg](https://github.com/kokhp/claude-tg) | Hooks-based: permission requests and questions go to Telegram, answers are typed back into the terminal. |
| [ar90n/claude-inbox](https://github.com/ar90n/claude-inbox) | Bridge → task queue → `claude -p` workers, one session per chat. |
| [nnikolovskiii/optibot](https://github.com/nnikolovskiii/optibot) | SQLite inbox, systemd timers, dispatcher, headless workers, report PDFs. |

## Telegram MCP servers

These connect a Telegram *account* (or bot) to an MCP client so the agent can
read and send chats itself. Different job from a session bridge, but useful
when the agent needs to act inside Telegram rather than talk through it:

[telemcp](https://github.com/telemcp/telemcp),
[chigwell/telegram-mcp](https://github.com/chigwell/telegram-mcp),
[mcp-telegram](https://github.com/mcp-telegram/mcp-telegram),
[bstuff/telegram-mcp](https://github.com/bstuff/telegram-mcp),
[resccrew/telegram-mcp](https://github.com/resccrew/telegram-mcp),
[beautyfree/mcp-telegram](https://github.com/beautyfree/mcp-telegram),
[alexandertsai/mcp-telegram](https://github.com/alexandertsai/mcp-telegram).

## What we already do that the ecosystem converges on

- **One poller, many sessions.** Every serious multi-session project ends up
  with a single `getUpdates` owner and a fan-out (hub, broker, router). Our
  `poll` + inbox is the same shape, plus a claim cursor so no message is
  answered twice.
- **Long polling, no open port.** Everyone does this; webhooks are rare and
  need a public endpoint.
- **Ack reactions.** 👀 on receipt is the common signal that the bot saw it.
- **Access control by numeric id.** Pairing is just a way to learn the id.

## What is worth borrowing

Ordered by value for this setup:

1. **Outbox with retry.** `send` retries only when the request never left the
   machine. A 429 or a 5xx loses the message. `notify.py` already has an
   outbox; the bridge could reuse that pattern. Medium value, small change.
2. **Push instead of a 3 second poll in `wait`.** Routers nudge the session
   (`tmux send-keys`) the moment a message lands. Our pull loop is simpler
   and survives restarts better, so only change this if latency starts to
   matter.
3. **Topic-per-session routing.** If one bot should ever serve several
   sessions or rooms, forum topics are the routing key every project uses.
   Our bridge is single-group by design; keep it that way until needed.
4. **Completion reactions.** 👀 on receipt, ✅/👍 when the session answered.
   Cheap feedback, no new text.
5. **Permission relay.** The official connector is the ready-made path, but
   it costs ~1.2k tokens per request. A Claude Code `PermissionRequest` hook
   that sends the prompt over Telegram and waits for the answer is the
   lighter alternative if an unattended session ever needs approvals.
6. **Skill instead of MCP where schema cost matters.** MCP tool schemas sit in
   context every turn; a skill loads only when used. The connector only has
   three small tools, so this is a note, not a change.

## What is not worth copying

- Full session-management UIs, mini apps and dashboards. They solve a bigger
  problem than we have.
- Running the agent as a Telegram *user* account (MTProto). It is powerful
  and fragile (session revocation, bans), and a bot identity is enough here.
- Webhooks. No public endpoint is a feature.

## Our distinctive bits

- The **origin signature** convention: every message ends with machine,
  session and sender, attached by code. Closest analogue in the ecosystem is a
  session-name prefix.
- **One daemon, no MCP in the session**: the collector is the only Telegram
  reader, and sessions share its inbox with a claim cursor instead of each
  holding the bot.
