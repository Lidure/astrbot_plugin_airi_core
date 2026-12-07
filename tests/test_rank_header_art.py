"""Regression coverage for the offline illustrated Poke rank header."""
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


class RankHeaderArtTests(unittest.TestCase):
    def test_bundled_art_is_transparent_and_panorama(self):
        paths = poke_stats.RANK_HEADER_ART_PATHS
        self.assertEqual(len(paths), 9)
        for path in paths:
            with self.subTest(path=path.name):
                with Image.open(path) as source:
                    self.assertEqual(source.mode, "RGBA")
                    self.assertGreaterEqual(source.width / source.height, 2.8)
                    alpha_min, alpha_max = source.getchannel("A").getextrema()
                    self.assertEqual(alpha_min, 0)
                    self.assertGreaterEqual(alpha_max, 250)
                art = poke_stats._load_rank_header_art(path, 510, 172)
                self.assertIsNotNone(art)
                self.assertLessEqual(art.width, 510)
                self.assertLessEqual(art.height, 172)

    def test_shuffled_variants_cover_every_asset_without_adjacent_repeats(self):
        with patch.object(poke_stats, "_rank_header_pending", []), \
             patch.object(poke_stats, "_rank_header_last", None):
            assets = [poke_stats._load_rank_header_art(p, 510, 172)
                      for p in poke_stats.RANK_HEADER_ART_PATHS]
            expected = {id(a) for a in assets}
            count = len(assets)
            seen = [id(poke_stats._choose_rank_header_art(510, 172)) for _ in range(count * 3)]
            self.assertEqual(len(expected), count)
            for i in range(0, len(seen), count):
                self.assertEqual(set(seen[i:i+count]), expected)
            self.assertTrue(all(a != b for a, b in zip(seen, seen[1:])))

    def test_partial_asset_failure_keeps_valid_variants(self):
        with tempfile.TemporaryDirectory() as tmp:
            valid = poke_stats.RANK_HEADER_ART_PATHS[:2]
            with patch.object(poke_stats, "RANK_HEADER_ART_PATHS",
                              (*valid, Path(tmp) / "missing.png")), \
                 patch.object(poke_stats, "_rank_header_pending", []), \
                 patch.object(poke_stats, "_rank_header_last", None):
                arts = [poke_stats._choose_rank_header_art(510, 172) for _ in range(6)]
                self.assertTrue(all(a is not None for a in arts))
                self.assertTrue(all(a is not b for a, b in zip(arts, arts[1:])))

    def test_art_only_changes_reserved_right_side_for_normal_title(self):
        box = (34, 32, 926, 32 + poke_stats.RANK_HEADER_HEIGHT)
        data = dict(title="今日Poke榜", subtitle="当前群 · 今日榜 · 04:00 刷新",
                    updated_at="2026-12-07 17:19:00")
        actual = Image.new("RGB", (960, 250), "white")
        fallback = actual.copy()
        poke_stats.draw_rank_header(actual, box, **data)
        with patch.object(poke_stats, "_choose_rank_header_art", return_value=None):
            poke_stats.draw_rank_header(fallback, box, **data)
        bounds = ImageChops.difference(actual, fallback).getbbox()
        self.assertIsNotNone(bounds)
        self.assertGreaterEqual(bounds[0], 926 - 20 - poke_stats.RANK_HEADER_ART_WIDTH)
        self.assertGreaterEqual(bounds[1], 32)
        self.assertLessEqual(bounds[2], 926)
        self.assertLessEqual(bounds[3], 32 + poke_stats.RANK_HEADER_HEIGHT)

    def test_long_header_text_fits_reserved_column(self):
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

    def test_rank_replies_survive_missing_or_invalid_asset_without_changing_rows(self):
        entries = [("123", 10), ("456", 5), ("789", 2)]
        summary = {
            "entries": entries,
            "display_names": {"123": "测试一", "456": "测试二", "789": "测试三"},
            "total_pokes": 17, "unique_users": 3, "total_groups": 3,
            "is_daily": True, "is_global_scope": False,
            "target_user_id": "456", "target_user_count": 5,
            "group_total_rank": 1, "group_total_groups": 3,
            "updated_at": "2026-12-07 17:19:00",
        }
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            corrupt = tmp / "bad.png"
            corrupt.write_bytes(b"not an image")
            for render in (render_poke_rank_image, render_group_rank_image):
                kwargs = dict(title="今日Poke榜", subtitle="今日榜",
                              summary=summary, avatar_cache=_NoNetworkCache())
                skin = (rank_backgrounds.RANK_THEMES[0], None)
                renderer_module = (poke_stats if render is render_poke_rank_image else group_rank_renderer)
                with patch.object(renderer_module, "choose_rank_background", return_value=skin):
                    art = render(tmp / "art.png", **kwargs)
                for invalid in (tmp / "missing.png", corrupt):
                    with self.subTest(renderer=render.__module__, asset=invalid.name):
                        poke_stats._load_rank_header_art.cache_clear()
                        try:
                            with patch.object(poke_stats, "RANK_HEADER_ART_PATHS", (invalid,)), \
                                 patch.object(renderer_module, "choose_rank_background", return_value=skin):
                                fallback = render(tmp / "fallback.png", **kwargs)
                        finally:
                            poke_stats._load_rank_header_art.cache_clear()
                        with Image.open(art) as a, Image.open(fallback) as b:
                            self.assertEqual(a.size, b.size)
                            lower = (0, 32 + poke_stats.RANK_HEADER_HEIGHT, a.width, a.height)
                            self.assertIsNone(ImageChops.difference(a.crop(lower), b.crop(lower)).getbbox())
                            self.assertIsNotNone(ImageChops.difference(a, b).getbbox())


if __name__ == "__main__":
    unittest.main()
