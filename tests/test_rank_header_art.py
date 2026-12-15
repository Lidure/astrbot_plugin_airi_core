"""Regression coverage for the text-only Poke rank header."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw

import poke_stats
import rank_backgrounds
import group_rank_renderer
from avatar_rank_renderer import render_poke_rank_image
from group_rank_renderer import render_group_rank_image


class _NoNetworkCache:
    def get(self, _id):
        return None


class RankHeaderTests(unittest.TestCase):
    def test_header_uses_full_text_width_without_loading_art(self):
        box = (34, 32, 926, 32 + poke_stats.RANK_HEADER_HEIGHT)
        canvas = Image.new("RGB", (960, 250), "white")
        with patch.object(poke_stats, "_draw_fitted_header_text") as fitted, \
             patch.object(poke_stats.Image, "open", side_effect=AssertionError("unexpected art load")):
            poke_stats.draw_rank_header(canvas, box, title="今日Poke榜",
                                        subtitle="今日榜", updated_at="2026-12-07 17:19:00")
        self.assertEqual(poke_stats.RANK_HEADER_HEIGHT, 84)
        self.assertEqual(fitted.call_count, 1)
        self.assertEqual(fitted.call_args.args[1], "今日Poke榜")
        self.assertTrue(fitted.call_args.kwargs["center_y"])
        for call in fitted.call_args_list:
            self.assertEqual(call.args[4], 926 - 30 - (34 + 30))

    def test_summary_chips_and_no_footer(self):
        summary={"total_pokes":335,"unique_users":4,"group_total_rank":3,"group_total_groups":27}
        self.assertEqual(poke_stats.build_rank_header_stats(summary),["被戳总数 335 次","参与用户 4 人","群排名 3/27"])
        self.assertEqual(poke_stats.build_rank_header_stats({**summary,"is_global_scope":True}),["被戳总数 335 次","参与用户 4 人"])
        self.assertEqual(poke_stats.build_rank_header_stats({"total_pokes":335,"total_groups":27},group_board=True),["被戳总数 335 次","参与群聊 27 群"])
        box=(34,32,926,116)
        canvas=Image.new("RGB",(960,148),"white")
        with patch.object(poke_stats,"_draw_fitted_header_text") as fitted:
            poke_stats.draw_rank_header(canvas,box,title="今日Poke榜",subtitle="unused",updated_at=None,
                colors=rank_backgrounds.LIGHT,stats=["被戳总数 335 次","参与用户 4 人","群排名 3/27"])
        calls=fitted.call_args_list
        self.assertEqual(len(calls),4)
        self.assertTrue(all(c.args[3]==74 for c in calls))
        title=calls[-1].args
        self.assertLessEqual(title[2]+title[4],min(c.args[2] for c in calls[:-1]))
        self.assertEqual(title[1],"今日Poke榜")

    def test_normal_stats_fit_without_truncation(self):
        for title, labels in (
            ("今日Poke总榜", ["被戳总数 81 次", "参与用户 29 人"]),
            ("今日Poke榜", ["被戳总数 1,545 次", "参与用户 23 人", "群排名 3/27"]),
            ("历史群聊Poke榜", ["被戳总数 123,456 次", "参与群聊 1,234 群"]),
        ):
            with self.subTest(title=title):
                canvas = Image.new("RGB", (960,148), "white")
                draw = ImageDraw.Draw(canvas)
                with patch.object(poke_stats, "_draw_fitted_header_text") as fitted:
                    poke_stats.draw_rank_header(canvas,(34,32,926,116),title=title,
                        subtitle="",updated_at=None,colors=rank_backgrounds.LIGHT,stats=labels)
                for call in fitted.call_args_list:
                    _,label,x,y,width,size,min_size,color = call.args
                    bbox=draw.textbbox((0,0),label,font=poke_stats._load_font(min_size,True))
                    self.assertLessEqual(bbox[2]-bbox[0],width)
                    self.assertGreaterEqual(x,64)
                    self.assertLessEqual(x+width,926)
                self.assertEqual(fitted.call_args_list[-1].args[1],title)

    def test_long_header_text_fits_available_width(self):
        canvas = Image.new("RGB", (960, 150), "white")
        draw = ImageDraw.Draw(canvas)
        poke_stats._draw_fitted_header_text(
            draw, "Airi 历史群聊 Poke 排行榜" * 3, 68, 20, 400,
            38, 27, "#57334E", bold=True,
        )
        bounds = ImageChops.difference(canvas, Image.new("RGB", canvas.size, "white")).getbbox()
        self.assertIsNotNone(bounds)
        self.assertGreaterEqual(bounds[0], 68)
        self.assertLessEqual(bounds[2], 468)
        self.assertLessEqual(bounds[3], 75)

    def test_rank_replies_use_shared_text_header_and_background(self):
        summary = {
            "entries": [("123", 10), ("456", 5), ("789", 2)],
            "display_names": {"123": "测试一", "456": "测试二", "789": "测试三"},
            "total_pokes": 17, "unique_users": 3, "total_groups": 3,
            "is_daily": True, "is_global_scope": False,
            "target_user_id": "456", "target_user_count": 5,
            "group_total_rank": 1, "group_total_groups": 3,
            "updated_at": "2026-12-07 17:19:00",
        }
        with tempfile.TemporaryDirectory() as tmp:
            for render, module in ((render_poke_rank_image, poke_stats),
                                   (render_group_rank_image, group_rank_renderer)):
                with self.subTest(renderer=render.__module__):
                    skin = (rank_backgrounds.RANK_THEMES[0], None)
                    with patch.object(module, "choose_rank_background", return_value=skin) as choose, \
                         patch.object(module, "draw_rank_header", wraps=poke_stats.draw_rank_header) as header:
                        output = render(Path(tmp) / "rank.png", title="今日Poke榜",
                                        subtitle="今日榜", summary=summary,
                                        avatar_cache=_NoNetworkCache())
                    choose.assert_called_once()
                    header.assert_called_once()
                    with Image.open(output) as image:
                        image.load()
                        self.assertEqual(image.width, 960)


if __name__ == "__main__":
    unittest.main()
