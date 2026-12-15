import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image
import rank_backgrounds as bg
from config_sections import PATHS, option
from console_api import validate_settings

LIGHT="poke_background_light_opacity"
DARK="poke_background_dark_opacity"

class OpacityTests(unittest.TestCase):
    def setUp(self):
        self.original_root=bg._gallery_root
        self.original_settings=bg._settings.copy()
        bg.configure_rank_background(None,bg.GALLERY_DEFAULTS)

    def tearDown(self):
        bg.configure_rank_background(self.original_root,self.original_settings)

    def test_defaults_exactly_match_approved_preview(self):
        self.assertEqual(bg.palette(bg.FALLBACK)["panel"][1],150)
        self.assertEqual(bg.palette(bg.FALLBACK)["row"][1],72)
        self.assertEqual(bg.palette(bg.FALLBACK_DARK)["panel"][1],150)
        self.assertEqual(bg.palette(bg.FALLBACK_DARK)["row"][1],74)
        for key in (LIGHT,DARK):
            self.assertEqual(PATHS[key],("poke_settings",key))
            self.assertEqual(option({},key,59),59)

    def test_independent_controls_and_fixed_header_footer(self):
        bg.configure_rank_background(None,{**bg.GALLERY_DEFAULTS,LIGHT:40,DARK:90})
        light,dark=bg.palette(bg.FALLBACK),bg.palette(bg.FALLBACK_DARK)
        self.assertEqual(light["panel"][1],102)
        self.assertEqual(dark["panel"][1],230)
        self.assertLess(light["row"][1],72)
        self.assertGreater(dark["row"][1],74)
        for colors,base in ((light,bg.LIGHT),(dark,bg.DARK)):
            for key in ("header","query","footer","name","count"):
                self.assertEqual(colors[key],base[key])
        self.assertEqual(bg.LIGHT["panel"][1],150)
        self.assertEqual(bg.DARK["panel"][1],150)

    def test_invalid_values_and_api_validation(self):
        self.assertEqual(validate_settings({LIGHT:40,DARK:90}),{LIGHT:40,DARK:90})
        for val in (39,91,True,59.5,"59",None):
            with self.subTest(value=val):
                with self.assertRaises(ValueError): validate_settings({LIGHT:val})
                bg.configure_rank_background(None,{**bg.GALLERY_DEFAULTS,LIGHT:val})
                self.assertEqual(bg.palette(bg.FALLBACK)["panel"][1],150)

    def test_opacity_only_preserves_shuffle_state(self):
        bg.configure_rank_background(None,bg.GALLERY_DEFAULTS)
        with patch.object(bg,"_pending",{False:[bg.RANK_THEMES[0]],True:[]}),patch.object(bg,"_last",{False:bg.RANK_THEMES[0]}):
            bg.configure_rank_background(None,{**bg.GALLERY_DEFAULTS,LIGHT:70})
            self.assertEqual(bg._pending[False],[bg.RANK_THEMES[0]])
            self.assertEqual(bg._last[False],bg.RANK_THEMES[0])
            bg.configure_rank_background(None,{**bg.GALLERY_DEFAULTS,LIGHT:70,"poke_background_source":"builtin"})
            self.assertEqual(bg._pending[False],[])
            self.assertEqual(bg._last,{})

    def test_actual_composite_changes_with_opacity(self):
        base=Image.new("RGB",(100,100),"#247699")
        results=[]
        for strength in (40,59,90):
            bg.configure_rank_background(None,{**bg.GALLERY_DEFAULTS,LIGHT:strength})
            colors=bg.palette(bg.FALLBACK)
            im=base.copy()
            bg.glass_panel(im,(0,0,99,99),0,colors["panel"])
            bg.glass_panel(im,(1,1,98,98),0,colors["row"])
            results.append(im.getpixel((50,50))[0])
        self.assertEqual(results,sorted(set(results)))

if __name__=="__main__": unittest.main()
