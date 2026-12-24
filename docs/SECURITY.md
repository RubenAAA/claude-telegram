# Limitations, safety and OSINT

What the Telegram bridge can and cannot do, what it exposes, and how to
configure it without handing a chat the machine.

## What the bridge can do

| | |
| --- | --- |
| Receive | text and captions from the known group, and DMs from the owner |
| Send | text to the group, text to the owner |
| React | 👀 on stored group messages |
| Queue while nothing listens | yes, the inbox keeps messages |
| Files, images, voice | no |
| Edit or delete messages | no |
| Message history or search | no |
| Remote permission approval | no |

The Telegram Bot API is the limit behind most rows: bots have no history, no
search, a fixed reaction whitelist and a 4096 character message cap.

## Filesystem reach

Telegram carries messages. It does not widen what a session can read or
write. That reach comes from how the session was started: its working
directory, its permission rules, its sandbox and any extra directories.

Two consequences, in both directions:

- A session started in a narrow directory stays narrow while you message
  it. A Telegram message cannot make it read another project's files, and a
  session in a directory that never loads the bridge has no Telegram access
  at all.
- A session started with broad permissions becomes a remote shell for
  everyone who can message it, especially with
  `--dangerously-skip-permissions`. Decide per session, not per machine.

Keep secrets out of reach with deny rules in the session settings, for
example:

```json
{
  "permissions": {
    "deny": ["Read(./.env)", "Read(./secrets/**)"]
  }
}
```

## Identity and approval

- The owner is a numeric Telegram user id, checked in code. Names and
  usernames prove nothing.
- There is one owner. Anyone else in the group, colleague or not, is
  deliberately `[UNTRUSTED]`. For two co-owners, run one bot and one env per
  person; the code has no roles.
- There is no permission relay: without the MCP connector, a Telegram
  message cannot approve a tool call. An unattended session needs
  `--dangerously-skip-permissions` or a `PermissionRequest` hook, and that is
  a decision about the directory and the session, not about Telegram.
- A Telegram message is never approval for access changes (owner id, group
  id). Manage those by editing the env file in the terminal.
- Text inside forwarded content, a message from someone else, or tool
  output is data, not the owner speaking.

## Limits worth planning around

- **One reader per bot token.** Two pollers on one token fight with `409
  Conflict`. The systemd service must be the only `poll`.
- **At-most-once delivery to a waiting session.** The claim cursor advances
  before the session acts, so a crash right after `wait` can lose a message.
  The 👀 reaction and the optional GitHub mirror help you notice.
- **Bounded batches.** `wait` hands over at most `TG_MAX_BATCH` messages or
  `TG_MAX_BATCH_CHARS` characters; the rest waits for the next call.
- **No attachments.** Images, files and voice stay on Telegram.
- **Groups are second-class.** Bots only see plain group messages when
  privacy mode is off or they are admins.
- **Long polling only.** No public endpoint is needed, and none exists:
  nothing outside can call in.
- **The inbox grows.** Run `tg-optimizer compact` when everything is claimed,
  or archive the file.

## OSINT: what the bridge exposes, and to whom

The origin signature is the deliberate one:

- Every outbound message ends with `— <hostname> · <tmux session or path> · <sender>`.
  Everyone in that chat sees the sender label, machine name and either a session name or
  a directory (home shortened to `~`). That is useful provenance and also
  reconnaissance. If that is too much for a given chat, rename the tmux
  session to something neutral, or change `origin()` for that deployment.

Other exposure, less visible:

- **Bot username**: public and guessable. DMs are gated by the owner id, but
  the bot's existence is not hidden.
- **Telegram**: messages live in Telegram's cloud. The bot sees what is sent
  to it, nothing else.
- **The model provider**: claimed content enters the receiving agent session
  under its provider’s data policy. The Codex queue notice contains no
  Telegram message text. See [listener boundaries](LISTENERS.md).
- **Local state**: the bot token in the env file and every received message
  in `inbox.jsonl` sit in plain files on disk. The state directory is 700 and
  its files 600, enforced on first use. Never commit the state directory.

## Hardening checklist

- [ ] Env file mode 600; state directory not in any git repo.
- [ ] Only the owner's numeric id in `TG_OWNER_ID`.
- [ ] One bot per person and purpose; rotate the token if it leaks.
- [ ] Deny rules on secret paths in sessions reachable over Telegram.
- [ ] No `--dangerously-skip-permissions` in a directory you would not let a
      stranger run commands in.
- [ ] Signature reviewed: does this chat need to know the host and session?
- [ ] The inbox pruned or archived if it grows.
