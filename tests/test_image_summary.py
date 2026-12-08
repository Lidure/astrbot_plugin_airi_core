import asyncio
from copy import deepcopy
import random
import unittest

from config_sections import option
from console_api import validate_settings
from image_summary import ImageSummaryHook, make_selector, rewrite_params


def config(*rules, chance=100, enabled=True):
    return {"chat_settings": {
        "image_summary_enabled": enabled,
        "image_summary_probability": chance,
        "image_summary_rules": list(rules),
    }}


def image(**data):
    return {"type": "image", "data": {"file": "test.webp", **data}}


class ImageSummaryTests(unittest.TestCase):
    def test_default_disabled_and_zero_chance(self):
        params = {"message": [image()]}
        for cfg in ({}, config("x", enabled=False), config("x", chance=0), config("x|0"), config("bad|x")):
            self.assertIs(rewrite_params("send_group_msg", params, cfg), params)

    def test_regular_and_animated_images_and_no_mutation(self):
        params = {"message": [image(), image(sub_type=1, summary="old"), {"type": "face", "data": {"id": 1}}, image(emoji_id="market")]}
        before = deepcopy(params)
        result = rewrite_params("send_private_msg", params, config("[爱莉]"))
        self.assertEqual(params, before)
        self.assertEqual(result["message"][0]["data"]["summary"], "[爱莉]")
        self.assertEqual(result["message"][1]["data"]["summary"], "[爱莉]")
        self.assertEqual(result["message"][1]["data"]["sub_type"], 1)
        self.assertIs(result["message"][2], params["message"][2])
        self.assertIs(result["message"][3], params["message"][3])

    def test_nested_forward_preserves_reference_and_ids(self):
        params = {"messages": [
            {"type": "node", "data": {"id": "123"}},
            {"type": "node", "data": {"user_id": 9, "content": [
                {"type": "node", "data": {"name": "A", "content": [image()]}}
            ]}}
        ]}
        result = rewrite_params("send_group_forward_msg", params, config("hi"))
        self.assertIs(result["messages"][0], params["messages"][0])
        self.assertEqual(result["messages"][1]["data"]["user_id"], 9)
        self.assertEqual(result["messages"][1]["data"]["content"][0]["data"]["content"][0]["data"]["summary"], "hi")
        self.assertNotIn("summary", params["messages"][1]["data"]["content"][0]["data"]["content"][0]["data"])

    def test_cq_code_escaping_and_literal(self):
        params = {"message": "hello[CQ:image,file=x,summary=old][CQ:face,id=4][CQ:image,file=y,emoji_id=market]"}
        result = rewrite_params("send_msg", params, config("a,[b]&"))
        self.assertEqual(result["message"], "hello[CQ:image,file=x,summary=a&#44;&#91;b&#93;&amp;][CQ:face,id=4][CQ:image,file=y,emoji_id=market]")
        params["auto_escape"] = True
        self.assertIs(rewrite_params("send_msg", params, config("x")), params)

    def test_non_send_and_empty_rules(self):
        params = {"message": [image()]}
        self.assertIs(rewrite_params("get_msg", params, config("hi")), params)
        self.assertIs(rewrite_params("send_msg", params, config()), params)

    def test_weights_and_probability_seeded(self):
        choose = make_selector(config("a|70", "b|30", "c|0", chance=80), random.Random(31415))
        draws = [choose() for _ in range(10000)]
        self.assertNotIn("c", draws)
        self.assertLess(abs(draws.count("a") / len(draws) - .56), .025)
        self.assertLess(abs(draws.count("b") / len(draws) - .24), .025)
        self.assertLess(abs(draws.count(None) / len(draws) - .20), .025)
        choose = make_selector(config("a", "b"), random.Random(897))
        self.assertLess(abs(sum(choose() == "a" for _ in range(2000)) / 2000 - .5), .04)

    def test_config_validation(self):
        values = ["abc,def", "test|0", "test|20", "test|20"]
        self.assertEqual(validate_settings({"image_summary_enabled": True, "image_summary_probability": 75, "image_summary_rules": values}),
                         {"image_summary_enabled": True, "image_summary_probability": 75, "image_summary_rules": values})
        for bad in ({"image_summary_probability": 101}, {"image_summary_enabled": 1},
                    {"image_summary_rules": ["bad|-1"]}, {"image_summary_rules": ["|3"]},
                    {"image_summary_rules": ["x|100001"]}, {"image_summary_rules": ["a\nb"]}):
            with self.assertRaises(ValueError):
                validate_settings(bad)

    def test_actual_cqhttp_dynamic_action_and_reload(self):
        from aiocqhttp import CQHttp

        class FakeApi:
            async def call_action(self, action, **params):
                return action, params

        async def run():
            original = CQHttp.call_action
            bot = object.__new__(CQHttp)
            bot._api = FakeApi()
            cfg = config("one")
            hook = ImageSummaryHook(CQHttp, lambda: cfg, self.fail)
            replacement = None
            try:
                action, sent = await bot.send_group_msg(group_id=123, message=[image()])
                self.assertEqual(action, "send_group_msg")
                self.assertEqual(sent["message"][0]["data"]["summary"], "one")
                cfg["chat_settings"]["image_summary_rules"] = ["two"]
                _, sent = await bot.call_action("send_private_msg", message=[image()])
                self.assertEqual(sent["message"][0]["data"]["summary"], "two")
                wrapper = CQHttp.call_action
                replacement = ImageSummaryHook(CQHttp, lambda: config("three"), self.fail)
                self.assertIs(CQHttp.call_action, wrapper)
                hook.close()
                _, sent = await bot.send_private_msg(message=[image()])
                self.assertEqual(sent["message"][0]["data"]["summary"], "three")
                replacement.close()
                self.assertIs(CQHttp.call_action, original)
                _, sent = await bot.send_private_msg(message=[image()])
                self.assertNotIn("summary", sent["message"][0]["data"])
            finally:
                if replacement:
                    replacement.close()
                hook.close()
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
