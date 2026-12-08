import asyncio
import os
import subprocess
import sys
import random
import unittest
from copy import deepcopy
from unittest.mock import patch, Mock

from console_api import validate_settings
from sticker_trigger import DEFAULTS, StickerStreaks, count_stickers, dispatch_command


def config(**updates):
    data = {**DEFAULTS, "sticker_trigger_enabled": True}
    data.update({"sticker_trigger_" + key: value for key, value in updates.items()})
    return {"chat_settings": data}


def sticker(subtype=1, summary="[动画表情]"):
    return {"type": "image", "data": {"file": "x.gif", "sub_type": subtype, "summary": summary}}


def text(value="hello"):
    return {"type": "text", "data": {"text": value}}


def raw(mid, group="1", user="10", bot="99", message=None, **extra):
    return {"post_type": "message", "message_type": "group", "group_id": group,
            "user_id": user, "self_id": bot, "message_id": mid,
            "message": [sticker()] if message is None else message, **extra}


class StreakTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.streak = StickerStreaks(clock=lambda: self.now, rng=random.Random(55))

    def test_five_cross_sender_stickers_and_reset(self):
        cfg = config(cooldown_sec=0)
        for i in range(4):
            self.assertIsNone(self.streak.observe(raw(i+1, user=str(10+i)), cfg))
        self.assertEqual(self.streak.observe(raw(5), cfg), "/抽表情")
        self.assertIsNone(self.streak.observe(raw(6), cfg))

    def test_raw_subtype_not_label(self):
        self.assertEqual(count_stickers(raw(1, message=[sticker("1", "[爱莉]"), sticker(1), text(" ")])), 2)
        for data in ([sticker(0)], [text("[动画表情]")], [sticker(True)],
                     [sticker(), text("lol")], [sticker(), sticker(0)],
                     [{"type": "image", "data": {"file": "x.gif", "summary": "[动画表情]"}}]):
            self.assertEqual(count_stickers(raw(1, message=data)), 0)

    def test_text_and_mixed_reset_multi_image_counts(self):
        cfg = config()
        self.assertIsNone(self.streak.observe(raw(1, message=[sticker()] * 4), cfg))
        self.assertIsNone(self.streak.observe(raw(2, message=[text()]), cfg))
        self.assertIsNone(self.streak.observe(raw(3), cfg))
        self.assertIsNone(self.streak.observe(raw(4, message=[sticker(), text()]), cfg))
        self.assertEqual(self.streak.observe(raw(5, message=[sticker()] * 5), cfg), "/抽表情")

    def test_group_bot_platform_and_private_isolation(self):
        cfg = config(count=2)
        self.assertIsNone(self.streak.observe(raw(1), cfg, "p1"))
        self.assertIsNone(self.streak.observe(raw(2, group="2"), cfg, "p1"))
        self.assertIsNone(self.streak.observe(raw(3, bot="88"), cfg, "p1"))
        self.assertIsNone(self.streak.observe(raw(4), cfg, "p2"))
        self.assertIsNone(self.streak.observe(raw(5, user="99"), cfg, "p1"))
        self.assertIsNone(self.streak.observe(raw(6, message_type="private"), cfg, "p1"))
        self.assertIsNone(self.streak.observe(raw(7, post_type="notice"), cfg, "p1"))
        self.assertIsNone(self.streak.observe(raw(8, post_type="message_sent"), cfg, "p1"))
        self.assertEqual(self.streak.observe(raw(9), cfg, "p1"), "/抽表情")

    def test_interval_cooldown_and_duplicates(self):
        cfg = config(count=2, interval_sec=60, cooldown_sec=30)
        self.assertIsNone(self.streak.observe(raw(1), cfg))
        self.assertIsNone(self.streak.observe(raw(1), cfg))
        self.now += 61
        self.assertIsNone(self.streak.observe(raw(2), cfg))
        self.now += 1
        self.assertEqual(self.streak.observe(raw(3), cfg), "/抽表情")
        self.assertIsNone(self.streak.observe(raw(4, message=[sticker()] * 5), cfg))
        self.now += 30
        self.assertIsNone(self.streak.observe(raw(5), cfg))
        self.assertEqual(self.streak.observe(raw(6), cfg), "/抽表情")

    def test_probability_zero_and_miss_reset(self):
        cfg = config(count=2, probability=0)
        for i in range(5):
            self.assertIsNone(self.streak.observe(raw(i+1), cfg))
        cfg = config(count=2, probability=50, cooldown_sec=0)
        self.streak.rng = Mock()
        self.streak.rng.randrange.side_effect = [99, 1]
        for i in range(3):
            self.assertIsNone(self.streak.observe(raw(i+10), cfg))
        self.assertEqual(self.streak.observe(raw(13), cfg), "/抽表情")

    def test_whitelist_same_sender_and_config_change(self):
        cfg = config(count=2, groups=["1"], cross_users=False)
        self.assertIsNone(self.streak.observe(raw(1, group="2", message=[sticker()] * 10), cfg))
        self.assertIsNone(self.streak.observe(raw(2, user="10"), cfg))
        self.assertIsNone(self.streak.observe(raw(3, user="11"), cfg))
        self.assertEqual(self.streak.observe(raw(4, user="11"), cfg), "/抽表情")
        cfg = config(count=2, groups=["1"], cross_users=False, command="/抽表情 2")
        self.assertIsNone(self.streak.observe(raw(5, user="11"), cfg))
        self.assertEqual(self.streak.observe(raw(6, user="11"), cfg), "/抽表情 2")
        self.assertIsNone(self.streak.observe(raw(7), config(enabled=False)))
        self.assertIsNone(self.streak.observe(raw(8), cfg))

    def test_validation(self):
        expected = {"sticker_trigger_enabled": True, "sticker_trigger_count": 5,
                    "sticker_trigger_command": "/抽表情 2", "sticker_trigger_probability": 80,
                    "sticker_trigger_groups": ["12345"], "sticker_trigger_cross_users": False}
        self.assertEqual(validate_settings(expected), expected)
        for junk in ({"sticker_trigger_count": 0}, {"sticker_trigger_probability": 101},
                     {"sticker_trigger_command": "test"}, {"sticker_trigger_command": "/x\n/y"},
                     {"sticker_trigger_groups": ["abc"]}, {"sticker_trigger_cooldown_sec": -1}):
            with self.assertRaises(ValueError):
                validate_settings(junk)


class DispatchTests(unittest.TestCase):
    def test_real_framework_filter_and_handler_dispatch(self):
        # Earlier unit tests deliberately install AstrBot stubs in sys.modules.
        # Isolate this real-framework check in a fresh Python interpreter.
        if os.environ.get("AIRI_STICKER_FRAMEWORK_SMOKE") != "1":
            env = dict(os.environ, AIRI_STICKER_FRAMEWORK_SMOKE="1")
            run = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", "tests",
                 "-p", "test_sticker_trigger.py", "-k", "test_real_framework_filter_and_handler_dispatch"],
                env=env, capture_output=True, text=True, timeout=90,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            if "skipped=1" in run.stderr:
                self.skipTest("AstrBot runtime not installed for framework smoke test")
            return
        try:
            import astrbot.api.platform
        except ModuleNotFoundError as exc:
            if exc.name in ("astrbot", "astrbot.api", "astrbot.api.platform"):
                self.skipTest("AstrBot runtime not installed")
            raise
        from aiocqhttp import Event
        from astrbot.api.platform import AstrBotMessage, MessageMember, MessageType, PlatformMetadata
        from astrbot.api.message_components import Image
        from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import AiocqhttpMessageEvent
        from astrbot.core.star.filter.command import CommandFilter
        from astrbot.core.star.filter.permission import PermissionTypeFilter, PermissionType
        from astrbot.core.star.star import star_map, StarMetadata
        from astrbot.core.star.star_handler import StarHandlerMetadata, EventType, star_handlers_registry

        # A real OneBot event and real registered command filter, with an
        # isolated handler/transport instead of sending any QQ message.
        msg = AstrBotMessage()
        msg.type = MessageType.GROUP_MESSAGE
        msg.self_id, msg.group_id, msg.sender = "99", "123", MessageMember("11", "群友")
        msg.message_id = "5"
        msg.message, msg.message_str = [Image(file="x")], ""
        msg.raw_message = Event(raw(5, group="123", user="11"))
        meta = PlatformMetadata("aiocqhttp", "test", "local")
        source = AiocqhttpMessageEvent("", msg, meta, "123", Mock())
        source.role = "admin"  # the automation must not inherit administrator role
        source.plugins_name = ["gallery"]
        captured, sent, warns = [], [], []
        class Gallery:
            async def draw(self, event, count: int = 1):
                captured.append((event.get_group_id(), event.get_sender_id(), event.role, count,
                                 event.get_message_str(), event.call_llm))
                yield event.plain_result("image result")
        gallery = Gallery()
        handler = StarHandlerMetadata(EventType.AdapterMessageEvent, "fake.draw", "draw", "fake", Gallery.draw, [])
        handler.event_filters = [CommandFilter("抽表情", handler_md=handler)]
        handler.handler = gallery.draw
        md = StarMetadata(name="gallery", author="test", activated=True)
        context = Mock()
        context.get_config.return_value = {"disabled_plugins": [], "locale": "zh-CN"}

        async def fake_send(event, result):
            sent.append((event.get_group_id(), result.chain[0].text))

        async def run():
            with patch.dict(star_map, {"fake": md}), patch.object(
                star_handlers_registry, "get_handlers_by_event_type", return_value=[handler]
            ), patch.object(AiocqhttpMessageEvent, "send", fake_send):
                self.assertTrue(await dispatch_command(source, context, "/抽表情 2", warns.append))
                self.assertEqual(captured, [("123", "11", "member", 2, "抽表情 2", True)])
                self.assertEqual(sent, [("123", "image result")])
                self.assertEqual(source.get_message_str(), "")
                self.assertEqual(source.role, "admin")
                self.assertEqual(source.message_obj.raw_message["message"][0]["type"], "image")

                # Unknown and explicit privileged commands must never execute.
                self.assertFalse(await dispatch_command(source, context, "/unknown", warns.append))
                handler.event_filters.append(PermissionTypeFilter(PermissionType.ADMIN))
                self.assertFalse(await dispatch_command(source, context, "/抽表情", warns.append))
                handler.event_filters.pop()
                context.get_config.return_value = {"disabled_plugins": ["gallery"]}
                self.assertFalse(await dispatch_command(source, context, "/抽表情", warns.append))
                context.get_config.return_value = {"disabled_plugins": []}
                md.reserved = True
                self.assertFalse(await dispatch_command(source, context, "/抽表情", warns.append))
                self.assertEqual(len(captured), 1)
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
