import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, AsyncMock
from group_guard import GroupGuard, GroupGuardHook

class Profile(dict):
    def __init__(self, entries=()):
        super().__init__(platform_settings={"id_blacklist": list(entries)}, admins_id=["333", "astrbot"])
        self.save_config = Mock()

def raw(**changes):
    return dict(dict(post_type="notice", notice_type="group_decrease", sub_type="kick_me",
                     group_id=123, self_id=456, user_id=456, operator_id=789), **changes)

class Adapter:
    def __init__(self):
        self.bot = SimpleNamespace(call_action=AsyncMock())
    def meta(self):
        return SimpleNamespace(id="qq")
    async def convert_message(self, event):
        return event

class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.p, self.p2 = Profile(["999"]), Profile()
        self.settings = {}
        self.guard = GroupGuard(SimpleNamespace(confs={"default":self.p,"other":self.p2},
                 default_conf=self.p), lambda:self.settings, Mock())
        self.adapter = Adapter()

    async def test_kick_persists_native_and_dedup(self):
        self.assertTrue(await self.guard.handle(self.adapter, raw()))
        self.assertTrue(await self.guard.handle(self.adapter, raw()))
        self.assertEqual(self.p["platform_settings"]["id_blacklist"], ["999","123"])
        self.assertEqual(self.p2["platform_settings"]["id_blacklist"], ["123"])
        self.p.save_config.assert_called_once()
        self.p2.save_config.assert_called_once()
        self.adapter.bot.call_action.assert_awaited_once()

    async def test_no_false_positive(self):
        for changes in [{"sub_type":"leave"}, {"sub_type":"disband"}, {"sub_type":"kick","user_id":222},
                        {"user_id":222}, {"operator_id":456}, {"operator_id":None},
                        {"group_id":False}, {"group_id":None}, {"self_id":""}]:
            self.assertFalse(await self.guard.handle(self.adapter, raw(**changes)))
        self.p.save_config.assert_not_called()
        self.adapter.bot.call_action.assert_not_awaited()

    async def test_invite_and_direct_join(self):
        invite = raw(post_type="request", request_type="group", sub_type="invite", flag="abc",group_id=999,user_id=789)
        self.assertTrue(await self.guard.handle(self.adapter, invite))
        self.adapter.bot.call_action.assert_awaited_with("set_group_add_request",self_id=456,
            flag="abc",sub_type="invite",approve=False,reason="该群已在 AstrBot 黑名单中")
        self.assertTrue(await self.guard.handle(self.adapter, raw(notice_type="group_increase", group_id=999)))
        self.adapter.bot.call_action.assert_awaited_with("set_group_leave",self_id=456,group_id=999,is_dismiss=False)
        self.assertFalse(await self.guard.handle(self.adapter, dict(invite,group_id=555)))
        self.assertFalse(await self.guard.handle(self.adapter, raw(notice_type="group_increase", group_id=999,user_id=222)))

    async def test_switches_and_save_failure(self):
        self.settings.update(auto_blacklist=False,reject_reentry=False)
        self.assertFalse(await self.guard.handle(self.adapter,raw()))
        self.assertFalse(await self.guard.handle(self.adapter,raw(notice_type="group_increase",group_id=999)))
        self.settings.update(auto_blacklist=True)
        self.p.save_config.side_effect=OSError("disk")
        self.assertTrue(await self.guard.handle(self.adapter,raw()))
        self.assertFalse(self.guard.blocked("123"))
        self.adapter.bot.call_action.assert_not_awaited()

    async def test_hook_reload_and_unload(self):
        original = Adapter.convert_message
        h1 = GroupGuardHook(Adapter,self.guard)
        h2 = GroupGuardHook(Adapter,self.guard)
        try:
            h1.close()
            self.assertIsNone(await self.adapter.convert_message(raw()))
            self.assertEqual(await self.adapter.convert_message(raw(sub_type="leave")),raw(sub_type="leave"))
        finally:
            h2.close()
        self.assertIs(Adapter.convert_message,original)

    async def test_manual_unblock_and_failed_api(self):
        self.p["platform_settings"]["id_blacklist"].remove("999")
        self.assertFalse(await self.guard.handle(self.adapter,raw(notice_type="group_increase",group_id=999)))
        self.p["platform_settings"]["id_blacklist"].append("qq:GroupMessage:999")
        self.adapter.bot.call_action.side_effect=RuntimeError("offline")
        self.assertTrue(await self.guard.handle(self.adapter,raw(notice_type="group_increase",group_id=999)))

    async def test_pending_invite_rejected_in_chat_and_web(self):
        from request_approval import RequestApprovalManager
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            manager = RequestApprovalManager(Path(tmp)/"pending.json")
            manager.group_blocked = self.guard.blocked
            item = manager.store.add(dict(kind="group_invite", group_id="999", flag="flag"))
            client = SimpleNamespace(set_group_add_request=AsyncMock())
            event = SimpleNamespace(bot=client, get_sender_id=lambda:"333")
            msg = await manager.review(event,item["request_id"],approve=True,approval_qq="333")
            self.assertIn("黑名单",msg)
            msg = await manager.review_from_web(item["request_id"],approve=True,client=client)
            self.assertIn("黑名单",msg)
            client.set_group_add_request.assert_not_awaited()
            self.assertIsNotNone(manager.store.get(item["request_id"]))

    async def test_auto_accept_snowluma_private_card(self):
        self.guard.auto_accept_invites = lambda: True
        invite = raw(post_type="request",request_type="group",sub_type="invite",
                     group_id=123,user_id=789,invited_id=456,flag="slreq:1:654:123:2:0")
        self.assertTrue(await self.guard.handle(self.adapter,invite))
        self.assertTrue(await self.guard.handle(self.adapter,invite))
        self.adapter.bot.call_action.assert_awaited_once_with("set_group_add_request",
            self_id=456,flag="slreq:1:654:123:2:0",sub_type="invite",approve=True)
        self.p.save_config.assert_not_called()

    async def test_auto_accept_blacklist_priority_and_bad_invites(self):
        self.guard.auto_accept_invites = lambda: True
        invite = raw(post_type="request",request_type="group",sub_type="invite",
                     group_id=999,user_id=789,invited_id=456,flag="slreq:1:654:999:2:0")
        self.assertTrue(await self.guard.handle(self.adapter,invite))
        self.adapter.bot.call_action.assert_awaited_once_with("set_group_add_request",
            self_id=456,flag="slreq:1:654:999:2:0",sub_type="invite",approve=False,
            reason="该群已在 AstrBot 黑名单中")
        self.adapter.bot.call_action.reset_mock()
        for changes in ({"invited_id":111},{"flag":""},{"flag":"slreq:1:654:111:2:0"},
                        {"flag":"slreq:1:654:999:1:0"},{"user_id":456}):
            self.assertTrue(await self.guard.handle(self.adapter,dict(invite,**changes)))
        self.assertFalse(await self.guard.handle(self.adapter,dict(invite,sub_type="add")))
        self.assertFalse(await self.guard.handle(self.adapter,dict(invite,post_type="message")))
        self.settings["reject_reentry"]=False
        self.assertTrue(await self.guard.handle(self.adapter,dict(invite,flag="new")))
        self.adapter.bot.call_action.assert_not_awaited()

    async def test_auto_accept_off_and_api_failure_dedup(self):
        invite = raw(post_type="request",request_type="group",sub_type="invite",
                     group_id=123,user_id=789,invited_id=456,flag="abc")
        self.assertFalse(await self.guard.handle(self.adapter,invite))
        self.guard.auto_accept_invites = lambda: True
        self.adapter.bot.call_action.side_effect=RuntimeError("timeout")
        self.assertTrue(await self.guard.handle(self.adapter,invite))
        self.assertTrue(await self.guard.handle(self.adapter,invite))
        self.adapter.bot.call_action.assert_awaited_once()

    async def test_manual_approval_respects_exact_session_blacklist(self):
        self.p["platform_settings"]["id_blacklist"] = ["qq:GroupMessage:999"]
        self.assertTrue(self.guard.blocked("999"))
        self.assertTrue(self.guard.blocked("999", "qq"))
        self.assertFalse(self.guard.blocked("999", "other"))
        self.assertFalse(self.guard.blocked("99"))
