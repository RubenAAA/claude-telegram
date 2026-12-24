import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from claude_telegram import Inbox
from claude_telegram.notify import watch


class NotificationTest(unittest.TestCase):
    def test_two_sessions_can_only_claim_a_row_once(self):
        with TemporaryDirectory() as root:
            Inbox(Path(root)).append({"update_id": 1})
            with ThreadPoolExecutor(max_workers=2) as pool:
                batches = list(pool.map(lambda _: Inbox(Path(root)).claim(), range(2)))
            self.assertEqual(sorted(map(len, batches)), [0, 1])

    def test_only_owner_dm_wakes_and_claim_is_separate(self):
        with TemporaryDirectory() as root:
            inbox = Inbox(Path(root))
            wake = Mock()
            for kind, sender in [("group", 1), ("private", None), ("private", 2)]:
                inbox.append(dict(chat_type=kind, grupo="private chat", de_id=sender, update_id=1))
            watch(inbox, "1", iter([True, False]).__next__, wake, interval=0)
            wake.assert_not_called()
            inbox.claim()
            inbox.append(dict(chat_type="private", de_id=1, update_id=2))
            watch(inbox, "1", iter([True, True, False]).__next__, wake, interval=0)
            wake.assert_called_once_with()
            self.assertEqual(inbox.claim()[0]["update_id"], 2)
            self.assertEqual(inbox.unclaimed(), [])

    def test_codex_adapter_queues_only_a_fixed_notice(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from uuid import uuid4

        from claude_telegram.codex import watch_thread

        with TemporaryDirectory() as root:
            cfg = SimpleNamespace(data_dir=Path(root), owner_id="1")
            thread = str(uuid4())
            Inbox(cfg.data_dir).append(dict(chat_type="private", de_id=1, update_id=3, texto="private body"))
            with patch("claude_telegram.codex.loaded", side_effect=[True, True, False]), \
                    patch("time.sleep"), patch("subprocess.run") as queue:
                watch_thread(thread, cfg, tool="example-bridge")
            queue.assert_called_once()
            argv = queue.call_args.args[0]
            self.assertEqual(argv[:5], ["codex", "queue", "--thread", thread, "--message"])
            self.assertIn("example-bridge take", argv[5])
            self.assertNotIn("private body", argv[5])
            self.assertEqual(Inbox(cfg.data_dir).pending(), 1)
