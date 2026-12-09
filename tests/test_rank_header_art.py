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
        self.assertEqual(fitted.call_count, 3)
        for call in fitted.call_args_list:
            self.assertEqual(call.args[4], 926 - 34 - (34 + 34))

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
