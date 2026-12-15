"""Regression tests for the 49 reusable offline leaderboard skins."""
from datetime import datetime, timedelta, timezone
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageColor

import rank_backgrounds as bg
import poke_stats
import group_rank_renderer
from avatar_rank_renderer import render_poke_rank_image


class NoNetworkCache:
    def get(self, _):
        return None


class BackgroundTests(unittest.TestCase):
    def test_full_pool_has_text_free_portrait_assets(self):
        self.assertEqual(len(bg.RANK_THEMES), 49)
        self.assertEqual(len({t.name for t in bg.RANK_THEMES}), 49)
        self.assertEqual(sum(t.dark for t in bg.RANK_THEMES), 26)
        self.assertEqual(sum(not t.dark for t in bg.RANK_THEMES), 23)
        assets = {t.asset for t in bg.RANK_THEMES}
        self.assertEqual(len(assets), 48)
        self.assertEqual({p.stem for p in bg.ASSET_DIR.glob("*.webp")}, assets)
        self.assertNotIn("light-seaside", assets)
        self.assertNotIn("dark-street", assets)
        new_themes = {
            "light-retro-swimsuit": False,
            "light-retro-rose-stage": False,
            "dark-retro-gala": True,
            "dark-retro-jk": True,
        }
        themes = {t.name: t for t in bg.RANK_THEMES}
        for name, dark in new_themes.items():
            with self.subTest(new_theme=name):
                self.assertEqual(themes[name].dark, dark)
                with Image.open(bg.ASSET_DIR / (name + ".webp")) as img:
                    self.assertEqual(img.size, (1086, 1448))
        latest = {
            "light-retro-seaside-20261209": (False, (941, 1672)),
            "light-retro-catmaid-20261209": (False, (1086, 1448)),
            "light-retro-sakura-rooftop-20261209": (False, (941, 1672)),
            "dark-retro-moon-rooftop-20261209": (True, (941, 1672)),
        }
        for name, (dark, size) in latest.items():
            self.assertEqual(themes[name].dark, dark)
            with Image.open(bg.ASSET_DIR / (name + ".webp")) as img:
                self.assertEqual(img.size, size)
        for theme in bg.RANK_THEMES:
            with self.subTest(theme=theme.name):
                with Image.open(bg.ASSET_DIR / (theme.asset + ".webp")) as img:
                    img.load()
                    self.assertEqual(img.mode, "RGB")
                    self.assertGreater(img.height, img.width)

    def test_time_boundaries_in_beijing(self):
        times = ((5, 59, True), (6, 0, False), (17, 59, False), (18, 0, True),
                 (0, 0, True), (23, 59, True))
        china = timezone(timedelta(hours=8))
        for hour, minute, dark in times:
            with self.subTest(hour=hour, minute=minute):
                local = datetime(2026, 12, 8, hour, minute, tzinfo=china)
                self.assertEqual(bg._is_dark_time(local), dark)
                self.assertEqual(bg._is_dark_time(local.astimezone(timezone.utc)), dark)
                self.assertEqual(bg._is_dark_time(local.astimezone(timezone(timedelta(hours=-5)))), dark)
                self.assertEqual(bg.choose_rank_background(local)[0].dark, dark)

    def test_shuffle_rounds_and_boundary(self):
        with patch.object(bg, "_pending", {False: [], True: []}), patch.object(bg, "_last", {}):
            # Alternate periods to verify that they do not overwrite each other's shuffle bag.
            selected = {False: [], True: []}
            moments = {False: datetime(2026, 12, 8, 12), True: datetime(2026, 12, 8, 21)}
            expected = {dark: {theme.name for theme in bg.RANK_THEMES if theme.dark == dark}
                        for dark in moments}
            for _ in range(2 * max(map(len, expected.values()))):
                for dark, moment in moments.items():
                    if len(selected[dark]) < 2 * len(expected[dark]):
                        theme, source = bg.choose_rank_background(moment)
                        self.assertEqual(theme.dark, dark)
                        self.assertIsNotNone(source)
                        selected[dark].append(theme.name)
            for dark, names in selected.items():
                with self.subTest(dark=dark):
                    count = len(expected[dark])
                    self.assertEqual(set(names[:count]), expected[dark])
                    self.assertEqual(set(names[count:]), expected[dark])
                    self.assertTrue(all(a != b for a, b in zip(names, names[1:])))

    def test_all_missing_or_corrupt_returns_readable_same_mode_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "bad.webp").write_bytes(b"bad")
            with patch.object(bg, "ASSET_DIR", d), \
                 patch.object(bg, "_pending", {False: [], True: []}), \
                 patch.object(bg, "_last", {}), \
                 patch.object(bg, "RANK_THEMES", (
                     bg.RankTheme("missing-light", "missing", False),
                     bg.RankTheme("bad-light", "bad", False),
                     bg.RankTheme("missing-dark", "missing", True),
                     bg.RankTheme("bad-dark", "bad", True),
                 )):
                for hour, fallback in ((12, bg.FALLBACK), (21, bg.FALLBACK_DARK)):
                    with self.subTest(hour=hour):
                        theme, source = bg.choose_rank_background(datetime(2026, 12, 8, hour))
                        self.assertEqual(theme, fallback)
                        self.assertIsNone(source)
                        canvas = bg.create_rank_canvas(960, 532, theme, source)
                        self.assertEqual(canvas.size, (960, 532))

    def test_partial_corruption_does_not_force_a_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "bad.webp").write_bytes(b"bad")
            Image.new("RGB", (12, 16), "navy").save(d / "good.webp")
            bad = bg.RankTheme("bad", "bad", True)
            good = bg.RankTheme("good", "good", True)
            with patch.object(bg, "ASSET_DIR", d), \
                 patch.object(bg, "_pending", {False: [], True: [bad]}), \
                 patch.object(bg, "_last", {True: good}), \
                 patch.object(bg, "RANK_THEMES", (bad, good)):
                theme, source = bg.choose_rank_background(datetime(2026, 12, 8, 21))
                self.assertEqual(theme, good)
                self.assertIsNotNone(source)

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
            for theme in (bg.RANK_THEMES[0], bg.RANK_THEMES[-1], bg.FALLBACK, bg.FALLBACK_DARK):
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
                                self.assertGreaterEqual(img.height, 328)

    def test_translucent_rows_retain_worst_case_text_contrast(self):
        def luminance(rgb):
            channels = [v / 255 for v in rgb]
            linear = [v / 12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in channels]
            return sum(v*w for v,w in zip(linear,(.2126,.7152,.0722)))
        for dark, colors in ((False,bg.LIGHT),(True,bg.DARK)):
            for row in ("row","row_top"):
                with self.subTest(dark=dark,row=row):
                    image = Image.new("RGB",(80,80),"white" if dark else "black")
                    bg.glass_panel(image,(0,0,79,79),0,colors["panel"])
                    bg.glass_panel(image,(1,1,78,78),0,colors[row])
                    background = luminance(image.getpixel((30,30)))
                    for text in ("name","count"):
                        foreground=luminance(ImageColor.getrgb(colors[text]))
                        low,high=sorted((background,foreground))
                        self.assertGreaterEqual((high+.05)/(low+.05),4.5)
