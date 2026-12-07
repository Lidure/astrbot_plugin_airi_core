"""Regression tests for the 15 reusable offline leaderboard skins."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops

import rank_backgrounds as bg
import poke_stats
import group_rank_renderer
from avatar_rank_renderer import render_poke_rank_image


class NoNetworkCache:
    def get(self, _):
        return None


class BackgroundTests(unittest.TestCase):
    def test_full_pool_has_text_free_portrait_assets(self):
        self.assertEqual(len(bg.RANK_THEMES), 15)
        self.assertEqual(len({t.name for t in bg.RANK_THEMES}), 15)
        self.assertEqual(sum(t.dark for t in bg.RANK_THEMES), 9)
        for theme in bg.RANK_THEMES:
            with self.subTest(theme=theme.name):
                with Image.open(bg.ASSET_DIR / (theme.asset + ".webp")) as img:
                    img.load()
                    self.assertEqual(img.mode, "RGB")
                    self.assertGreater(img.height, img.width)

    def test_shuffle_rounds_and_boundary(self):
        with patch.object(bg, "_pending", []), patch.object(bg, "_last", None):
            selected = [bg.choose_rank_background()[0].name for _ in range(30)]
        expected = {t.name for t in bg.RANK_THEMES}
        self.assertEqual(set(selected[:15]), expected)
        self.assertEqual(set(selected[15:]), expected)
        self.assertTrue(all(a != b for a, b in zip(selected, selected[1:])))

    def test_all_missing_or_corrupt_returns_readable_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "bad.webp").write_bytes(b"bad")
            with patch.object(bg, "ASSET_DIR", d), patch.object(bg, "_pending", []), \
                 patch.object(bg, "_last", None), \
                 patch.object(bg, "RANK_THEMES", (bg.RankTheme("missing","missing",True),
                                                  bg.RankTheme("bad","bad",True))):
                theme, source = bg.choose_rank_background()
                self.assertEqual(theme, bg.FALLBACK)
                self.assertIsNone(source)
                self.assertEqual(bg.create_rank_canvas(960, 532, theme, source).size, (960, 532))

    def test_portrait_adapts_to_short_and_long_lists_without_stretch(self):
        theme = bg.RANK_THEMES[-1]
        art = bg._load_asset(bg.ASSET_DIR / (theme.asset + ".webp"))
        for height in (512, 926, 4200):
            with self.subTest(height=height):
                img = bg.create_rank_canvas(960, height, theme, art)
                self.assertEqual(img.size, (960, height))
                self.assertEqual(img.mode, "RGB")
                self.assertIsNotNone(ImageChops.difference(img, Image.new("RGB", img.size, bg.palette(theme)["base"])).getbbox())

    def test_both_rank_renderers_with_empty_and_sample_data(self):
        entries = [("123", 10), ("456", 5)]
        with tempfile.TemporaryDirectory() as tmp:
            for theme in (bg.RANK_THEMES[0], bg.RANK_THEMES[-1], bg.FALLBACK):
                art = bg._load_asset(bg.ASSET_DIR / (theme.asset + ".webp")) if theme.asset else None
                for renderer, module in ((render_poke_rank_image,poke_stats),
                                         (group_rank_renderer.render_group_rank_image,group_rank_renderer)):
                    for values in ([], entries):
                        with self.subTest(theme=theme.name, renderer=renderer.__module__, n=len(values)):
                            summary = dict(entries=values, total_pokes=sum(c for _,c in values),
                                           unique_users=len(values), total_groups=len(values),
                                           display_names={"123":"测试者","456":"第二位"},
                                           is_daily=True, is_global_scope=True,
                                           target_user_id="123" if values else None)
                            with patch.object(module,"choose_rank_background",return_value=(theme,art)):
                                path = renderer(Path(tmp)/"rank.png",title="今日Poke榜",
                                                subtitle="测试",summary=summary,avatar_cache=NoNetworkCache())
                            with Image.open(path) as img:
                                img.load()
                                self.assertEqual(img.width, 960)
                                self.assertGreater(img.height, 500)
