from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from PIL import Image
import rank_backgrounds as bg
from console_api import validate_settings, validate_combined_settings


class GalleryBackgroundTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.light = self.root / "AI绘图亮"
        self.dark = self.root / "AI绘图暗"
        self.light.mkdir()
        self.dark.mkdir()
        self.settings = {**bg.GALLERY_DEFAULTS, "poke_background_fallback": False}
        bg.configure_rank_background(self.root, self.settings)
        self.day = datetime(2026,12,9,12)
        self.night = datetime(2026,12,9,22)
    def tearDown(self):
        bg.configure_rank_background(None, {"poke_background_source":"builtin"})
        self.tmp.cleanup()
    def art(self, folder, name, color="pink"):
        Image.new("RGB", (90,120), color).save(folder/name)
    def choose(self, when):
        return bg.choose_rank_background(when)
    def test_hot_add_remove_and_independent_rounds(self):
        self.art(self.light,"1.webp")
        self.art(self.light,"2.png")
        self.art(self.dark,"3.jpg")
        first, im = self.choose(self.day)
        self.assertIsNotNone(im)
        self.assertEqual(self.choose(self.night)[0].asset,"3.jpg")
        second, _ = self.choose(self.day)
        self.assertNotEqual(first.asset,second.asset)
        self.art(self.light,"4.webp")
        self.assertEqual(self.choose(self.day)[0].asset,"4.webp")
        (self.light/first.asset).unlink()
        for _ in range(5):
            self.assertNotEqual(self.choose(self.day)[0].asset,first.asset)
        self.assertEqual(self.choose(self.night)[0].asset,"3.jpg")
    def test_broken_empty_and_symlink_fallback(self):
        (self.light/"bad.webp").write_bytes(b"garbage")
        self.art(self.dark,"night.webp")
        (self.light/"link.webp").symlink_to(self.dark/"night.webp")
        self.assertEqual(self.choose(self.day),(bg.FALLBACK,None))
        bg.configure_rank_background(self.root,{**self.settings,"poke_background_fallback":True})
        t,im=self.choose(self.day)
        self.assertFalse(t.dark)
        self.assertIsNotNone(im)
        self.assertFalse(t.name.startswith("gallery:"))
    def test_replacement_cache_invalidates_and_custom_time(self):
        self.art(self.light,"a.webp","red")
        self.art(self.dark,"b.webp","black")
        _,im=self.choose(self.day)
        self.assertGreater(im.getpixel((0,0))[0],200)
        self.art(self.light,"a.webp","blue")
        _,im=self.choose(self.day)
        self.assertGreater(im.getpixel((0,0))[2],200)
        bg.configure_rank_background(self.root,{**self.settings,"poke_background_day_start":"07:30","poke_background_night_start":"19:15"})
        self.assertTrue(self.choose(datetime(2026,12,9,7,29))[0].dark)
        self.assertFalse(self.choose(datetime(2026,12,9,7,30))[0].dark)
        self.assertTrue(self.choose(datetime(2026,12,9,19,15))[0].dark)
    def test_config_validation(self):
        self.assertEqual(validate_settings({"poke_background_light_category":"AI绘图亮"})["poke_background_light_category"],"AI绘图亮")
        for value in ("../private","/root","a\\b",".","..",""):
            with self.assertRaises(ValueError):
                validate_settings({"poke_background_light_category":value})
        with self.assertRaises(ValueError):
            validate_settings({"poke_background_day_start":"25:00"})
        with self.assertRaises(ValueError):
            validate_combined_settings({"poke_background_night_start":"18:00"},{"poke_background_day_start":"18:00"})
        self.assertEqual(bg.list_gallery_categories(self.root),sorted(["AI绘图亮","AI绘图暗"]))
    def test_animated_skipped(self):
        frames=[Image.new("RGB",(40,60),c) for c in ("red","blue")]
        frames[0].save(self.light/"a.gif",save_all=True,append_images=frames[1:],duration=150)
        self.assertEqual(self.choose(self.day),(bg.FALLBACK,None))

if __name__ == "__main__":
    unittest.main()
