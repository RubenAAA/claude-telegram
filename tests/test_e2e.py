"""End-to-end tests: the real CLI against a fake Telegram Bot API.

No network, no real token. Each test starts an HTTP server that answers like
Telegram and records what the bridge sent. Run from the repo root:

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs

from claude_telegram import Inbox, cli, format_batch, format_inbound, github_mirror, origin, signed_chunks


class FakeBotAPI(ThreadingHTTPServer):
    """Answers Bot API calls; `updates` queues the batches getUpdates returns."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.updates: list[list[dict]] = []
        self.sent: list[dict] = []
        self.reactions: list[dict] = []


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        params = {key: values[0] for key, values in parse_qs(self.rfile.read(length).decode()).items()}
        api, method = self.server, self.path.rsplit("/", 1)[-1]
        if method == "getUpdates":
            result = api.updates.pop(0) if api.updates else []
        elif method == "sendMessage":
            api.sent.append(params)
            result = {"message_id": len(api.sent)}
        elif method == "setMessageReaction":
            api.reactions.append(params)
            result = True
        else:
            result = True
        payload = json.dumps({"ok": True, "result": result}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


class BridgeTest(unittest.TestCase):
    def setUp(self):
        self.api = FakeBotAPI()
        threading.Thread(target=self.api.serve_forever, daemon=True).start()
        self.addCleanup(self.api.server_close)
        self.addCleanup(self.api.shutdown)
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.data = root / "data"
        conf = root / "env"
        conf.write_text(
            "TG_TOKEN=123:test\n"
            "TG_OWNER_ID=111\n"
            "TG_CHAT_ID=-100\n"
            f"TG_API_BASE=http://127.0.0.1:{self.api.server_port}\n"
        )
        env = patch.dict(os.environ, {"TG_CONFIG": str(conf), "TG_DATA_DIR": str(self.data), "TG_SENDER": "Claude"})
        env.start()
        self.addCleanup(env.stop)

    def run_cli(self, *argv) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(list(argv))
        return out.getvalue()

    def run_poll_briefly(self) -> None:
        """Run the poll loop until it has drained the queued batch, then stop it."""
        stop = threading.Event()
        worker = threading.Thread(target=cli.poll, args=(stop,))
        worker.start()
        try:
            deadline = time.time() + 5
            while time.time() < deadline and not (self.data / "offset").exists():
                time.sleep(0.02)
        finally:
            stop.set()
            worker.join(timeout=5)
        self.assertFalse(worker.is_alive(), "poll did not stop")

    @staticmethod
    def group_message(text: str, sender_id: int = 111, update_id: int = 7,
                      chat_id: int = -100, title: str = "Ops group") -> dict:
        return {"update_id": update_id, "message": {
            "message_id": update_id, "date": 1700000000, "text": text,
            "from": {"id": sender_id, "first_name": "Someone"},
            "chat": {"id": chat_id, "type": "supergroup", "title": title}}}

    def test_send_attaches_header_and_signature(self):
        self.run_cli("send", "hola")
        text = self.api.sent[0]["text"]
        self.assertTrue(text.startswith("🤖 Claude agent:\nhola\n"))
        self.assertRegex(text, r"\n— .+ · .+ · Claude$")

    def test_dm_attaches_signature_without_header(self):
        self.run_cli("dm", "hola")
        text = self.api.sent[0]["text"]
        self.assertTrue(text.startswith("hola\n"))
        self.assertRegex(text, r"\n— .+ · .+ · Claude$")
        self.assertEqual(self.api.sent[0]["chat_id"], "111")

    def test_sender_detection_and_override(self):
        for marker, expected in [({}, "Manual"), ({"INVOCATION_ID": "job"}, "Automation"),
                                 ({"CLAUDECODE": "1"}, "Claude"), ({"CODEX_THREAD_ID": "test"}, "Codex"),
                                 ({"ANTIGRAVITY_CONVERSATION_ID": "test"}, "Agy"),
                                 ({"ANTIGRAVITY_CONVERSATION_ID": "test", "CLAUDECODE": "1"}, "Agy"),
                                 ({"TG_SENDER": "agy", "CLAUDECODE": "1"}, "Agy"),
                                 ({"TG_SENDER": "unknown"}, "Manual"),
                                 ({"TG_SENDER": "manual", "CLAUDECODE": "1"}, "Manual")]:
            with self.subTest(marker=marker), patch.dict(os.environ, marker, clear=True):
                self.assertTrue(origin().endswith(" · " + expected))

    def test_codex_header_matches_every_signature(self):
        with patch.dict(os.environ, TG_SENDER="codex"):
            self.run_cli("send", "😀" * 4000)
        self.assertTrue(self.api.sent[0]["text"].startswith("🤖 Codex agent:"))
        for sent in self.api.sent:
            self.assertEqual(sent["text"].count(" · Codex"), 1)
            self.assertTrue(sent["text"].endswith(" · Codex"))
            self.assertLessEqual(len(sent["text"].encode("utf-16-le")), 8192)

    def test_owner_pairing_and_nonblocking_claim(self):
        conf = Path(os.environ["TG_CONFIG"])
        conf.write_text(conf.read_text().replace("TG_CHAT_ID=-100", "TG_PAIR_COMMAND=/link@example_bot\nTG_EXCLUDED=-3"))
        link = "/link@example_bot"
        forwarded = self.group_message(link, chat_id=-4, update_id=4)
        forwarded["message"]["forward_origin"] = {"type": "user"}
        self.api.updates.append([
            self.group_message("hello", chat_id=-1, update_id=1),
            self.group_message(link, sender_id=222, chat_id=-2, update_id=2),
            self.group_message(link, chat_id=-3, update_id=3), forwarded,
            self.group_message(link, chat_id=-5, update_id=5),
            self.group_message("ignored", chat_id=-1, update_id=6),
            self.group_message("accepted", chat_id=-5, update_id=7)])
        self.run_poll_briefly()
        self.assertEqual((self.data / "chat_id").read_text(), "-5")
        self.assertEqual(self.api.reactions, [])
        self.assertEqual(Inbox(self.data).pending(), 1)
        self.assertIn("accepted", self.run_cli("take"))
        self.assertIn("No unclaimed", self.run_cli("take"))

    def test_forwarded_owner_dm_is_untrusted(self):
        update = self.group_message("forwarded")
        update["message"].update(chat={"type": "private", "id": 111}, forward_date=123)
        self.api.updates.append([update])
        self.run_poll_briefly()
        self.assertIn("[UNTRUSTED]", self.run_cli("take"))

    def test_poll_stores_message_reacts_and_advances_offset(self):
        self.api.updates.append([self.group_message("hola")])
        self.run_poll_briefly()
        rows = Inbox(self.data).claim()
        self.assertEqual([row["texto"] for row in rows], ["hola"])
        self.assertEqual(len(self.api.reactions), 1)
        self.assertIn("👀", self.api.reactions[0]["reaction"])
        self.assertEqual((self.data / "offset").read_text(), "8")

    def test_poll_drops_messages_from_other_groups(self):
        self.api.updates.append([self.group_message("otro", chat_id=-999, title="Otro grupo")])
        self.run_poll_briefly()
        self.assertFalse((self.data / "inbox.jsonl").exists())

    def test_wait_claims_once_and_labels_the_owner(self):
        Inbox(self.data).append({"fecha": 1700000000, "de_id": 111, "de": "Owner", "usuario": "owner",
                                 "es_bot": False, "grupo": "Ops group", "texto": "hazlo"})
        out = self.run_cli("wait")
        self.assertIn("[OWNER]", out)
        self.assertIn("hazlo", out)
        self.assertEqual(Inbox(self.data).claim(), [])

    def test_outside_sender_is_labelled_untrusted(self):
        text = format_inbound({"fecha": 0, "de_id": 222, "de": "Guest", "usuario": "guest",
                               "es_bot": False, "grupo": "Ops group", "texto": "mira esto"}, owner_id="111")
        self.assertIn("[UNTRUSTED]", text)
        self.assertIn("outside request", text)
        self.assertNotIn("[OWNER]", text)

    def test_batch_notes_are_printed_once(self):
        rows = [{"fecha": 0, "de_id": 111, "de": "Owner", "usuario": "owner", "es_bot": False,
                 "grupo": "Ops group", "texto": f"mensaje {i}"} for i in range(3)]
        text = format_batch(rows, owner_id="111")
        self.assertEqual(text.count("OWNER = "), 1)
        self.assertEqual(text.count("[OWNER]"), 3)

    def test_wait_warns_when_the_collector_is_stale(self):
        self.data.mkdir(parents=True)
        (self.data / "latido").write_text(str(int(time.time()) - 3600))
        out = self.run_cli("wait")
        self.assertIn("has not reached Telegram", out)

    def test_send_splits_long_messages(self):
        self.run_cli("send", "x" * 9000)
        chunks = [sent["text"] for sent in self.api.sent]
        self.assertGreaterEqual(len(chunks), 3)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), 4096)
            self.assertRegex(chunk, r"\n— .+ · .+ · Claude$")
        self.assertTrue(chunks[0].startswith("🤖 "))
        self.assertFalse(chunks[1].startswith("🤖 "))

    def test_wait_is_bounded(self):
        conf = Path(os.environ["TG_CONFIG"])
        conf.write_text(conf.read_text() + "TG_MAX_BATCH=2\n")
        for i in range(5):
            Inbox(self.data).append({"fecha": 1700000000, "de_id": 111, "de": "Owner", "usuario": "owner",
                                     "es_bot": False, "grupo": "Ops group", "texto": f"m{i}"})
        out = self.run_cli("wait")
        self.assertEqual(out.count("[OWNER]"), 2)
        self.assertIn("3 more waiting", out)

    def test_corrupt_inbox_line_is_skipped(self):
        self.data.mkdir(parents=True)
        row = json.dumps({"fecha": 0, "de_id": 111, "de": "Owner", "usuario": "owner", "es_bot": False,
                          "grupo": "Ops group", "texto": "ok"})
        (self.data / "inbox.jsonl").write_text(row + "\nnot json\n" + row + "\n")
        self.assertEqual(len(Inbox(self.data).claim()), 2)

    def test_config_requires_owner(self):
        Path(os.environ["TG_CONFIG"]).write_text("TG_TOKEN=123:test\n")
        with self.assertRaises(SystemExit) as caught:
            self.run_cli("status")
        self.assertIn("TG_OWNER_ID", str(caught.exception))

    def test_group_with_the_same_title_is_rejected(self):
        self.data.mkdir(parents=True)
        (self.data / "chat_title").write_text("Ops group")
        self.api.updates.append([self.group_message("impostor", chat_id=-999, title="Ops group")])
        self.run_poll_briefly()
        self.assertFalse((self.data / "inbox.jsonl").exists())

    def test_signed_chunks_respect_telegram_limit(self):
        chunks = signed_chunks("y" * 10000)
        self.assertTrue(all(len(chunk) <= 4096 for chunk in chunks))
        self.assertTrue(all(chunk.endswith(origin()) for chunk in chunks))

    def test_send_grupo_without_text_is_a_usage_error(self):
        with self.assertRaises(SystemExit) as caught:
            self.run_cli("send", "--grupo", "x")
        self.assertEqual(caught.exception.code, 2)

    def test_compact_only_when_fully_claimed(self):
        inbox = Inbox(self.data)
        for _ in range(2):
            inbox.append({"fecha": 0, "de_id": 111, "de": "Owner", "usuario": "owner",
                          "es_bot": False, "grupo": "Ops group", "texto": "t"})
        self.assertEqual(len(inbox.claim(limit=1)), 1)
        self.assertFalse(inbox.compact())
        self.assertEqual(len(inbox.claim()), 1)
        self.assertTrue(inbox.compact())
        self.assertEqual(inbox.status(), (0, 0))

    def test_github_comment_already_on_telegram_is_not_repeated(self):
        inbox = Inbox(self.data)
        body = "Please check the deploy logs for the failing job, it looks like the token expired"
        inbox.append({"fecha": 0, "de_id": None, "de": "Guest", "usuario": "guest", "es_bot": False,
                      "grupo": "Ops group", "texto": f"Guest: {body}"})
        self.assertTrue(github_mirror._already_seen(inbox, body, "https://github.com/o/r/issues/1"))
        self.assertFalse(github_mirror._already_seen(inbox, "ok", "https://github.com/o/r/issues/2"))

    def test_corrupt_github_cursor_starts_fresh(self):
        self.data.mkdir(parents=True)
        state_path = self.data / "github_visto"
        state_path.write_text("not json")
        github_mirror.check("owner/repo", state_path, Inbox(self.data))
        self.assertIn("desde", json.loads(state_path.read_text()))

    def test_chunks_count_utf16_units(self):
        chunks = signed_chunks("😀" * 3000)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk.encode("utf-16-le")) // 2, 4096)


if __name__ == "__main__":
    unittest.main()
