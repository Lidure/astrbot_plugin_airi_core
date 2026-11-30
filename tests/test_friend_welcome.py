import importlib.util
import tempfile
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from test_friend_request_integration import load_main


class FriendWelcomeStoreTests(unittest.TestCase):
    def store_type(self):
        path = Path(__file__).resolve().parents[1] / "friend_welcome.py"
        spec = importlib.util.spec_from_file_location("friend_welcome_store_test_module", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.FriendWelcomeStore

    def test_claim_survives_restart_and_is_scoped_to_bot(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "welcome.sqlite3"
            cls = self.store_type()
            first = cls(path)
            self.assertTrue(first.claim("30001", "20001"))
            self.assertFalse(cls(path).claim("30001", "20001"))
            self.assertTrue(cls(path).claim("30002", "20001"))
            self.assertTrue(cls(path).claim("30001", "20002"))

    def test_concurrent_claims_only_one_wins_across_instances(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "welcome.sqlite3"
            cls = self.store_type()
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(lambda _: cls(path).claim("30001", "20001"), range(20)))
            self.assertEqual(sum(results), 1)

    def test_corrupt_database_fails_closed(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "welcome.sqlite3"
            path.write_bytes(b"corrupt data")
            with self.assertRaises(sqlite3.DatabaseError):
                self.store_type()(path).claim("30001", "20001")
            self.assertEqual(path.read_bytes(), b"corrupt data")


class FriendWelcomeNoticeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        module, _, cleanup = load_main()
        self.addCleanup(cleanup)
        module.Comp.Plain = lambda text: ("text", text)
        module.Comp.Image = types.SimpleNamespace(fromFileSystem=lambda path: ("image", path))
        self.plugin = object.__new__(module.Main)
        self.plugin.poke_stats_enabled = False
        self.plugin.welcome_enabled = False
        self.plugin.friend_welcome_enabled = True
        self.plugin.welcome_message = "AiriBot help"
        self.plugin.welcome_images = ["help.png"]
        self.plugin._get_welcome_image_paths = Mock(return_value=["/help.png"])
        self.plugin._friend_welcome_store = Mock()
        self.plugin._friend_welcome_store.claim.side_effect = [True, False]

    def event(self, **raw_changes):
        raw = dict(post_type="notice", notice_type="friend_add", self_id=30001, user_id=20001)
        raw.update(raw_changes)
        event = Mock()
        event.message_obj = types.SimpleNamespace(raw_message=raw)
        event.get_platform_name.return_value = "aiocqhttp"
        event.get_group_id.return_value = ""
        event.get_sender_id.return_value = "20001"
        event.get_self_id.return_value = "30001"
        event.is_private_chat.return_value = True
        event.chain_result.side_effect = lambda chain: types.SimpleNamespace(chain=chain)
        event.send = AsyncMock()
        return event

    async def notice(self, event):
        return [item async for item in self.plugin.on_notice_event(event)]

    async def test_new_friend_sends_same_help_chain_once(self):
        event = self.event()
        help_result, = [item async for item in self.plugin.help(event)]
        self.assertEqual(await self.notice(event), [])
        self.assertEqual(await self.notice(event), [])
        event.send.assert_awaited_once()
        self.assertEqual(event.send.await_args.args[0].chain, help_result.chain)
        self.assertEqual(help_result.chain, [("text", "AiriBot help"), ("image", "/help.png")])
        self.plugin._friend_welcome_store.claim.assert_called_with("30001", "20001")
        event.should_call_llm.assert_called_with(True)

    async def test_disabled_does_not_claim_or_send(self):
        self.plugin.friend_welcome_enabled = False
        event = self.event()
        await self.notice(event)
        event.send.assert_not_awaited()
        self.plugin._friend_welcome_store.claim.assert_not_called()

    async def test_only_successful_private_matching_notice_can_send(self):
        invalid = [self.event(post_type="request"), self.event(notice_type="group_increase"),
                   self.event(user_id=True), self.event(user_id="0"), self.event(user_id=30001),
                   self.event(self_id=99999), self.event(group_id=90123), self.event(user_id="20002")]
        other_platform = self.event(); other_platform.get_platform_name.return_value = "other"
        other_sender = self.event(); other_sender.get_sender_id.return_value = "99999"
        group = self.event(); group.get_group_id.return_value = "90123"
        invalid += [other_platform, other_sender, group]
        for event in invalid:
            with self.subTest(raw=event.message_obj.raw_message):
                await self.notice(event)
                event.send.assert_not_awaited()
        self.plugin._friend_welcome_store.claim.assert_not_called()

    async def test_empty_help_does_not_consume_claim(self):
        self.plugin.welcome_message = ""
        self.plugin._get_welcome_image_paths.return_value = []
        event = self.event()
        await self.notice(event)
        self.plugin._friend_welcome_store.claim.assert_not_called()
        event.send.assert_not_awaited()

    async def test_send_failure_is_not_replayed(self):
        event = self.event()
        event.send.side_effect = RuntimeError("uncertain network failure")
        await self.notice(event)
        await self.notice(event)
        event.send.assert_awaited_once()

    async def test_claim_failure_does_not_send(self):
        event = self.event()
        self.plugin._friend_welcome_store.claim.side_effect = OSError("disk unavailable")
        await self.notice(event)
        event.send.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
