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

    async def test_blacklist_snapshot_and_unblock_preserves_other_entries(self):
        self.p["platform_settings"]["id_blacklist"] = ["999", "qq:GroupMessage:999", "qq:FriendMessage:999", "1234"]
        self.p2["platform_settings"]["id_blacklist"] = [999, "other:GroupMessage:555"]
        self.assertEqual(self.guard.blacklist_snapshot(), [
            {"group_id":"555","profile_count":1},
            {"group_id":"999","profile_count":2},
            {"group_id":"1234","profile_count":1}])
        self.assertEqual(self.guard.unblock("999"),3)
        self.assertEqual(self.p["platform_settings"]["id_blacklist"],["qq:FriendMessage:999","1234"])
        self.assertEqual(self.p2["platform_settings"]["id_blacklist"],["other:GroupMessage:555"])
        self.assertFalse(self.guard.blocked("999"))
        self.p.save_config.assert_called_once()
        self.p2.save_config.assert_called_once()
        self.assertEqual(self.guard.unblock("999"),0)

    async def test_unblock_write_failure_restores_failed_profile(self):
        self.p.save_config.side_effect = OSError("disk")
        with self.assertRaises(OSError):
            self.guard.unblock("999")
        self.assertTrue(self.guard.blocked("999"))

    async def test_unhandled_invite_saved_without_manual_notification(self):
        import tempfile
        from pathlib import Path
        from request_approval import RequestApprovalManager
        with tempfile.TemporaryDirectory() as d:
            manager = RequestApprovalManager(Path(d)/"pending.json")
            async def queue(adapter, event, status):
                manager.queue_group_invite(event,status=status)
            self.guard.pending_invite = queue
            self.guard.resolved_invite = manager.store.remove_group_invites
            invite = raw(post_type="request",request_type="group",sub_type="invite",
                         group_id=123,user_id=789,invited_id=456,flag="slreq:1:654:123:2:0")
            self.assertTrue(await self.guard.handle(self.adapter,invite))
            self.assertTrue(await self.guard.handle(self.adapter,invite))
            rows=list(manager.store._data["requests"].values())
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]["source"],"snowluma_card")
            self.assertEqual(rows[0]["status"],"pending")
            self.adapter.bot.call_action.assert_not_awaited()
            self.guard.auto_accept_invites=lambda: True
            self.assertTrue(await self.guard.handle(self.adapter,invite))
            self.assertFalse(manager.store._data["requests"])

    async def test_auto_failure_is_pending_and_join_reconciles(self):
        import tempfile
        from pathlib import Path
        from request_approval import RequestApprovalManager
        with tempfile.TemporaryDirectory() as d:
            manager = RequestApprovalManager(Path(d)/"pending.json")
            async def queue(adapter, event, status):
                manager.queue_group_invite(event,status=status)
            self.guard.pending_invite=queue
            self.guard.resolved_invite=manager.store.remove_group_invites
            self.guard.auto_accept_invites=lambda: True
            self.adapter.bot.call_action.side_effect=RuntimeError("timeout")
            invite=raw(post_type="request",request_type="group",sub_type="invite",
                       group_id=123,user_id=789,invited_id=456,flag="slreq:1:654:123:2:0")
            self.assertTrue(await self.guard.handle(self.adapter,invite))
            rows=list(manager.store._data["requests"].values())
            self.assertEqual(rows[0]["status"],"uncertain")
            self.assertFalse(await self.guard.handle(self.adapter,raw(notice_type="group_increase",sub_type="invite",group_id=123)))
            self.assertFalse(manager.store._data["requests"])

    async def test_historical_invite_preserves_time_and_correct_bot(self):
        import tempfile
        from pathlib import Path
        from request_approval import RequestApprovalManager
        with tempfile.TemporaryDirectory() as d:
            manager = RequestApprovalManager(Path(d)/"pending.json")
            invite=raw(post_type="request",request_type="group",sub_type="invite",
                       group_id=123,user_id=789,invited_id=456,flag="slreq:1:654:123:2:0")
            item,new=manager.queue_group_invite(invite,status="historical",source="private_card",
                  nickname="邀请人",group_name="历史群",created_at="2026-12-11 20:28:30")
            self.assertTrue(new)
            self.assertEqual(item["created_at"],"2026-12-11 20:28:30")
            self.assertEqual(manager.queue_group_invite(invite)[1],False)
            self.assertEqual(manager.store.remove_group_invites("123","111"),0)
            client=SimpleNamespace(call_action=AsyncMock())
            result=await manager.review_from_web(item["request_id"],approve=True,client=client)
            self.assertIn("已同意",result)
            client.call_action.assert_awaited_once_with("set_group_add_request",self_id=456,
                flag="slreq:1:654:123:2:0",sub_type="invite",approve=True)
            self.assertIsNone(manager.store.get(item["request_id"]))

    async def test_group_profile_uses_invited_bot_and_preserves_historical_name(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from request_approval import RequestApprovalManager
        with tempfile.TemporaryDirectory() as d:
            manager=RequestApprovalManager(Path(d)/"pending.json")
            item,_=manager.queue_group_invite(raw(post_type="request",request_type="group",sub_type="invite",
                group_id=123,user_id=789,invited_id=456,flag="slreq:1:654:123:2:0"),
                group_name="旧群名",status="historical")
            client=SimpleNamespace(call_action=AsyncMock(return_value={
                "group_id":123,"group_name":"新群名","group_description":"<测试>\n简介",
                "group_memo":"群公告","member_count":70,"max_member_count":200,"group_create_time":1700000000}))
            with patch.object(manager,"group_avatar_data",return_value="data:image/jpeg;base64,YQ=="):
                p=await manager.refresh_group_profile(item["request_id"],client)
            self.assertEqual(p["name"],"新群名")
            self.assertEqual(p["description"],"<测试>\n简介")
            self.assertEqual(p["member_count"],70)
            client.call_action.assert_awaited_once_with("get_group_info",group_id=123,no_cache=False,self_id=456)
            saved=manager.store.get(item["request_id"])
            self.assertEqual(saved["group_name"],"旧群名")
            self.assertEqual(saved["status"],"historical")
            self.assertNotIn("flag",manager.public_group_profile(saved))
            client.call_action.return_value={"group_id":999,"group_name":"错误群"}
            with patch.object(manager,"group_avatar_data",return_value=""):
                with self.assertRaises(ValueError):
                    await manager.refresh_group_profile(item["request_id"],client)
            self.assertEqual(manager.store.get(item["request_id"])["group_profile"],p)

    async def test_missing_group_profile_is_unknown_not_zero(self):
        from request_approval import RequestApprovalManager
        p=RequestApprovalManager.normalize_group_profile("123",{"group_id":123,"group_name":"测试","member_count":0})
        self.assertIsNone(p["member_count"])
        self.assertIsNone(p["max_member_count"])
        with self.assertRaises(ValueError):
            RequestApprovalManager.normalize_group_profile("123",{"group_id":123,"group_name":""})

    async def test_invite_history_preserves_results_without_replaying_approval(self):
        import tempfile
        from pathlib import Path
        from request_approval import RequestApprovalManager
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"pending.json"
            manager=RequestApprovalManager(path)
            async def record(adapter,event,outcome):
                item,_=manager.queue_group_invite(event)
                manager.store.record_group_result(item,outcome,"auto",remove_pending=outcome!="uncertain")
            self.guard.invite_history=record
            self.guard.known_invite=manager.store.known_invite
            self.guard.resolved_invite=manager.store.remove_group_invites
            self.guard.auto_accept_invites=lambda: True
            invite=raw(post_type="request",request_type="group",sub_type="invite",
                       group_id=123,user_id=789,invited_id=456,flag="slreq:1:654:123:2:0")
            self.assertTrue(await self.guard.handle(self.adapter,invite))
            self.assertFalse(manager.store._data["requests"])
            row=next(iter(manager.store._data["history"].values()))
            self.assertEqual((row["outcome"],row["method"]),("approved","auto"))
            self.assertNotIn("flag",row)
            manager=RequestApprovalManager(path)
            self.assertTrue(manager.store.known_invite(invite))
            manager.store.remove_group_invites("123","456")
            row=next(iter(manager.store._data["history"].values()))
            self.assertEqual(row["outcome"],"joined")
            self.assertEqual(row["method"],"auto")
            self.assertIsNotNone(row.get("joined_at"))

    async def test_manual_history_and_retry_updates_same_record(self):
        import tempfile
        from pathlib import Path
        from request_approval import RequestApprovalManager
        with tempfile.TemporaryDirectory() as d:
            m=RequestApprovalManager(Path(d)/"pending.json")
            invite=raw(post_type="request",request_type="group",sub_type="invite",
                       group_id=123,user_id=789,invited_id=456,flag="slreq:1:654:123:2:0")
            item,_=m.queue_group_invite(invite)
            client=SimpleNamespace(call_action=AsyncMock(side_effect=RuntimeError("timeout")))
            self.assertIn("审批失败",await m.review_from_web(item["request_id"],approve=True,client=client))
            self.assertIsNotNone(m.store.get(item["request_id"]))
            self.assertEqual(m.store.history_item(item["request_id"])["outcome"],"uncertain")
            client.call_action.side_effect=None
            self.assertIn("拒绝",await m.review_from_web(item["request_id"],approve=False,client=client))
            self.assertIsNone(m.store.get(item["request_id"]))
            self.assertEqual(len(m.store._data["history"]),1)
            self.assertEqual(m.store.history_item(item["request_id"])["outcome"],"rejected")
            self.assertEqual(m.store.history_item(item["request_id"])["method"],"web")
