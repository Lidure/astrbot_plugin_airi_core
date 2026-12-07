import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from poke_milestones_web import register_milestone_routes


class PokeMilestoneWebTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Mock()
        self.state = {"enabled": True, "rules": [], "history": []}
        self.store.snapshot.return_value = self.state
        self.web = SimpleNamespace(
            request=SimpleNamespace(json=AsyncMock()),
            json_response=lambda data, *, status_code=200: (status_code, data),
        )
        context = Mock()
        register_milestone_routes(context, "airi", self.store, web=self.web)
        self.routes = {}
        for call in context.register_web_api.call_args_list:
            path, handler, methods, desc = call.args
            self.assertTrue(desc)
            self.assertTrue(path.startswith("/airi/poke-milestones/"))
            self.routes[tuple(methods), path.removeprefix("/airi/poke-milestones/")] = handler

    async def post(self, path, payload):
        self.web.request.json.return_value = payload
        return await self.routes[("POST",), path]()

    async def test_state_and_registered_routes(self):
        self.assertEqual(set(self.routes), {
            (("GET",), "state"), (("POST",), "settings"),
            (("POST",), "rules/save"), (("POST",), "rules/toggle"),
            (("POST",), "rules/delete"),
        })
        self.assertEqual(await self.routes[("GET",), "state"](), (200, self.state))
        self.web.request.json.assert_not_awaited()

    async def test_writes_call_store_and_return_fresh_state(self):
        rule = {"name": "第十次", "target": 10, "tolerance": 2, "mute_minutes": 1,
                "llm_enabled": True, "prompt": "轻轻吐槽", "enabled": True}
        for path, body, method, args in (
            ("settings", {"enabled": False}, "set_enabled", (False,)),
            ("rules/save", {**rule, "confirm_side_effects": True}, "save_rule", (rule,)),
            ("rules/save", {**rule, "id": "abc", "confirm_side_effects": True}, "save_rule", ({**rule, "id": "abc"},)),
            ("rules/toggle", {"id": "abc", "enabled": True, "confirm_side_effects": True}, "set_rule_enabled", ("abc", True)),
            ("rules/delete", {"id": "abc"}, "delete_rule", ("abc",)),
        ):
            with self.subTest(path=path):
                self.store.reset_mock()
                self.assertEqual(await self.post(path, body), (200, self.state))
                kwargs = {"confirmed": True} if method in ("save_rule", "set_rule_enabled") else {}
                getattr(self.store, method).assert_called_once_with(*args, **kwargs)
                expected_snapshot_calls = 2 if path in {"rules/save", "rules/toggle"} else 1
                self.assertEqual(self.store.snapshot.call_count, expected_snapshot_calls)
        self.web.request.json.assert_awaited_with(default=None)

    async def test_enabling_automatic_mute_requires_explicit_confirmation(self):
        code, data = await self.post("settings", {"enabled": True})
        self.assertEqual((code, data["status"]), (409, "error"))
        self.store.set_enabled.assert_not_called()
        self.assertEqual(await self.post("settings", {"enabled": True, "confirm_side_effects": True}), (200, self.state))
        self.store.set_enabled.assert_called_once_with(True)

    async def test_enabling_rule_while_global_switch_is_on_requires_confirmation(self):
        rule = {"name": "第十次", "target": 10, "tolerance": 2, "mute_minutes": 1,
                "llm_enabled": False, "prompt": "", "enabled": True}
        code, data = await self.post("rules/save", rule)
        self.assertEqual((code, data["status"]), (409, "error"))
        self.store.save_rule.assert_not_called()
        code, data = await self.post("rules/toggle", {"id": "abc", "enabled": True})
        self.assertEqual((code, data["status"]), (409, "error"))
        self.store.set_rule_enabled.assert_not_called()

    async def test_malformed_payloads_do_not_mutate(self):
        for path, body in (
            ("settings", None), ("rules/save", []), ("settings", {"enabled": "false"}),
            ("rules/toggle", {"id": "x", "enabled": 1}), ("rules/delete", {"id": ""}),
            ("rules/save", {"id": None}), ("rules/save", {"command": "/mute"}),
        ):
            with self.subTest(path=path, body=body):
                code, data = await self.post(path, body)
                self.assertEqual((code, data["status"]), (400, "error"))
                self.assertTrue(data["message"])
                self.assertEqual(self.store.mock_calls, [])

    async def test_store_errors_are_returned_to_bridge(self):
        self.store.save_rule.side_effect = ValueError("目标次数必须大于零")
        code, data = await self.post("rules/save", {"target": 0, "confirm_side_effects": True})
        self.assertEqual((code, data["message"]), (400, "目标次数必须大于零"))
        self.store.delete_rule.side_effect = KeyError("gone")
        code, data = await self.post("rules/delete", {"id": "gone"})
        self.assertEqual((code, data["status"]), (404, "error"))
        self.store.snapshot.assert_called_once_with()

    async def test_total_pure_llm_and_fixed_rules_roundtrip_with_real_store(self):
        import tempfile
        from pathlib import Path
        from poke_milestones import PokeMilestoneStore
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = PokeMilestoneStore(Path(tmp.name) / "milestones.json")
        ctx = Mock()
        register_milestone_routes(ctx, "airi", store, web=self.web)
        save = next(c.args[1] for c in ctx.register_web_api.call_args_list if c.args[0].endswith("rules/save"))
        body = dict(name="百戳达人", scope="total", target=100, tolerance=0, mute_seconds=0,
                    llm_enabled=True, message_enabled=False, enabled=False, prompt="纪念百次")
        self.web.request.json.return_value = body.copy()
        code, state = await save()
        self.assertEqual(code, 200)
        rule, = state["rules"]
        self.assertEqual(rule["scope"], "total")
        self.assertEqual(rule["mute_seconds"], 0)
        self.web.request.json.return_value = {**rule, "llm_enabled": False, "message_enabled": True, "message": "纪念"}
        code, state = await save()
        self.assertEqual(code, 200)
        self.assertEqual(state["rules"][0]["message"], "纪念")
        self.web.request.json.return_value = {**rule, "llm_enabled": False}
        self.assertEqual((await save())[0], 400)
        self.web.request.json.return_value = {**rule, "llm_enabled": False, "message_enabled": True, "message": " "}
        self.assertEqual((await save())[0], 400)

    async def test_global_enable_racing_with_save_requires_confirmation(self):
        import tempfile
        from pathlib import Path
        from poke_milestones import PokeMilestoneStore
        from unittest.mock import patch
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = PokeMilestoneStore(Path(tmp.name) / "milestones.json")
        ctx = Mock()
        register_milestone_routes(ctx, "airi", store, web=self.web)
        save = next(c.args[1] for c in ctx.register_web_api.call_args_list if c.args[0].endswith("rules/save"))
        old_snapshot = store.snapshot
        def racing_snapshot():
            snapshot = old_snapshot()
            store.set_enabled(True)
            return snapshot
        self.web.request.json.return_value = dict(name="抢占", target=100, tolerance=0, mute_seconds=0,
                                                  message_enabled=True, message="hello", enabled=True)
        with patch.object(store, "snapshot", side_effect=racing_snapshot):
            code, _ = await save()
        self.assertEqual(code, 409)
        self.assertEqual(store.snapshot()["rules"], [])

    async def test_global_enable_racing_with_toggle_requires_confirmation(self):
        import tempfile
        from pathlib import Path
        from poke_milestones import PokeMilestoneStore
        from unittest.mock import patch
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = PokeMilestoneStore(Path(tmp.name) / "milestones.json")
        rule = store.save_rule(dict(name="抢占", target=100, enabled=False))
        ctx = Mock()
        register_milestone_routes(ctx, "airi", store, web=self.web)
        toggle = next(c.args[1] for c in ctx.register_web_api.call_args_list if c.args[0].endswith("rules/toggle"))
        old_snapshot = store.snapshot
        def racing_snapshot():
            snapshot = old_snapshot()
            store.set_enabled(True)
            return snapshot
        self.web.request.json.return_value = {"id": rule["id"], "enabled": True}
        with patch.object(store, "snapshot", side_effect=racing_snapshot):
            code, _ = await toggle()
        self.assertEqual(code, 409)
        self.assertFalse(store.snapshot()["rules"][0]["enabled"])
