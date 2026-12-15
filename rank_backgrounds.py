"""Offline, reusable illustrated Poke leaderboard skins."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from threading import Lock
import random
import re
import warnings

from PIL import Image, ImageColor, ImageDraw, ImageOps


@dataclass(frozen=True)
class RankTheme:
    name: str
    asset: str
    dark: bool
    tint: int = 0


RANK_THEMES = (
    RankTheme("light-glass-soft", "light-glass", False, 62),
    RankTheme("light-glass-vivid", "light-glass", False, 20),
    *(RankTheme(f"light-{name}", f"light-{name}", False, 32)
      for name in ("cafe", "summer", "hanfu", "rose", "breakfast", "crossing",
                   "bookshop", "florist", "rehearsal", "retro-mug", "retro-grey",
                   "retro-sunhat", "retro-lemonade", "retro-garden", "retro-catmaid", "retro-toyshop",
                   "retro-swimsuit", "retro-rose-stage", "retro-seaside-20261209",
                   "retro-catmaid-20261209", "retro-sakura-rooftop-20261209")),
    *(RankTheme(f"dark-{name}", f"dark-{name}", True, 15)
      for name in ("star", "lantern", "concert", "rain", "reading",
                   "tea", "moon", "cat", "convenience", "sketchbook",
                   "bus", "balcony", "diner", "station", "retro-wine", "retro-slate",
                   "retro-seabreeze", "retro-festival", "retro-terrace",
                   "retro-catmaid", "retro-catplush", "retro-oldstreet", "retro-greenhouse",
                   "retro-gala", "retro-jk", "retro-moon-rooftop-20261209")),
)
ASSET_DIR = Path(__file__).resolve().parent / "assets" / "rank_backgrounds"
_lock = Lock()
_pending: dict[bool, list[RankTheme]] = {False: [], True: []}
_last: dict[bool, RankTheme] = {}
_BEIJING_TZ = timezone(timedelta(hours=8))


GALLERY_SUFFIXES = frozenset({".webp", ".png", ".jpg", ".jpeg", ".jfif", ".bmp", ".tif", ".tiff", ".gif"})
GALLERY_DEFAULTS = {"poke_background_source": "gallery",
                    "poke_background_light_opacity": 59,
                    "poke_background_dark_opacity": 59,
                    "poke_background_light_category": "AI绘图亮",
                    "poke_background_dark_category": "AI绘图暗",
                    "poke_background_day_start": "06:00",
                    "poke_background_night_start": "18:00",
                    "poke_background_fallback": True,
                    "poke_background_avoid_repeat": True}
_gallery_root: Path | None = None
_settings = {**GALLERY_DEFAULTS, "poke_background_source": "builtin"}
_gallery_pending = {False: [], True: []}
_gallery_seen = {False: set(), True: set()}
_gallery_last = {False: None, True: None}


def valid_category(value) -> bool:
    return (isinstance(value, str) and 0 < len(value) <= 100
            and value == value.strip() and value not in {".", "..", "generated"}
            and not any(c in value for c in "/\\")
            and not any(ord(c) < 32 or ord(c) == 127 for c in value))


def valid_clock(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value) is not None


def list_gallery_categories(root: Path | None) -> list[str]:
    if root is None:
        return []
    try:
        if root.is_symlink():
            return []
        return sorted(p.name for p in root.iterdir()
                      if valid_category(p.name) and not p.is_symlink() and p.is_dir())
    except OSError:
        return []


def configure_rank_background(root: Path | None, settings: dict) -> None:
    """Apply new settings atomically; do not disturb an unchanged shuffle bag."""
    global _gallery_root, _settings
    clean = {**GALLERY_DEFAULTS, **settings}
    if clean["poke_background_source"] not in ("gallery", "builtin"):
        clean["poke_background_source"] = "builtin"
    for k in ("poke_background_light_category", "poke_background_dark_category"):
        if not valid_category(clean[k]):
            clean[k] = GALLERY_DEFAULTS[k]
    for k in ("poke_background_day_start", "poke_background_night_start"):
        if not valid_clock(clean[k]):
            clean[k] = GALLERY_DEFAULTS[k]
    if clean["poke_background_day_start"] == clean["poke_background_night_start"]:
        clean["poke_background_day_start"], clean["poke_background_night_start"] = "06:00", "18:00"
    for k in ("poke_background_fallback", "poke_background_avoid_repeat"):
        if type(clean[k]) is not bool:
            clean[k] = GALLERY_DEFAULTS[k]
    for key in ("poke_background_light_opacity", "poke_background_dark_opacity"):
        value = clean[key]
        if type(value) is not int or not 40 <= value <= 90:
            clean[key] = GALLERY_DEFAULTS[key]
    with _lock:
        if root == _gallery_root and clean == _settings:
            return
        opacity_keys = {"poke_background_light_opacity", "poke_background_dark_opacity"}
        selection_changed = root != _gallery_root or any(
            clean.get(k) != _settings.get(k) for k in set(clean) | set(_settings) if k not in opacity_keys)
        _gallery_root, _settings = root, clean
        if not selection_changed:
            return
        for dark in (False, True):
            _gallery_pending[dark].clear()
            _gallery_seen[dark].clear()
            _gallery_last[dark] = None
            _pending[dark].clear()
        _last.clear()
        _load_gallery_asset.cache_clear()


def _gallery_candidates(dark: bool) -> list[Path]:
    root = _gallery_root
    category = _settings["poke_background_dark_category" if dark else "poke_background_light_category"]
    if root is None or not valid_category(category):
        return []
    folder = root / category
    try:
        if root.is_symlink() or folder.is_symlink() or not folder.is_dir():
            return []
        return sorted(p for p in folder.iterdir() if p.suffix.lower() in GALLERY_SUFFIXES
                      and not p.is_symlink() and p.is_file() and not p.name.startswith("."))
    except OSError:
        return []


@lru_cache(maxsize=4)
def _load_gallery_asset(path: Path, mtime_ns: int, size: int) -> Image.Image | None:
    try:
        if size <= 0 or size > 50 * 1024 * 1024 or path.is_symlink():
            return None
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path) as source:
                if source.width * source.height > 24_000_000:
                    return None
                if getattr(source, "is_animated", False):
                    return None
                source = ImageOps.exif_transpose(source)
                source.thumbnail((1800, 2600), Image.Resampling.LANCZOS)
                if "A" in source.getbands() or "transparency" in source.info:
                    rgba = source.convert("RGBA")
                    base = Image.new("RGBA", rgba.size, "white")
                    base.alpha_composite(rgba)
                    return base.convert("RGB")
                return source.convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        return None


def _choose_gallery(dark: bool):
    available = set(_gallery_candidates(dark))
    pending, seen = _gallery_pending[dark], _gallery_seen[dark]
    pending[:] = [p for p in pending if p in available]
    seen.intersection_update(available)
    if not _settings["poke_background_avoid_repeat"]:
        pending[:] = sorted(available)
        random.shuffle(pending)
    else:
        # Newly uploaded files join the current round immediately.
        added = sorted(available - seen - set(pending))
        random.shuffle(added)
        pending.extend(added)
        if not pending and available:
            seen.clear()
            pending.extend(sorted(available))
            random.shuffle(pending)
            if len(pending) > 1 and pending[-1] == _gallery_last[dark]:
                pending[0], pending[-1] = pending[-1], pending[0]
    while pending:
        path = pending.pop()
        seen.add(path)
        try:
            stat = path.stat()
            image = _load_gallery_asset(path, stat.st_mtime_ns, stat.st_size)
        except OSError:
            image = None
        if image is not None:
            _gallery_last[dark] = path
            return RankTheme("gallery:" + path.name, path.name, dark, 15 if dark else 32), image
    # A round ending with only bad images can still have valid prior choices.
    for path in sorted(available - seen if not seen else available):
        try:
            stat = path.stat()
            image = _load_gallery_asset(path, stat.st_mtime_ns, stat.st_size)
        except OSError:
            image = None
        if image is not None:
            seen.clear()
            seen.add(path)
            _gallery_last[dark] = path
            return RankTheme("gallery:" + path.name, path.name, dark, 15 if dark else 32), image
    return None

# The panels are translucent, while the text and avatars are opaque.
LIGHT = {
    "base": "#FFF3F9", "panel": ("#FFFFFF", 150), "footer": ("#FFFFFF", 188), "header": ("#FCE9F4", 197),
    "border": ("#FFFFFF", 214), "row_top": ("#FFE7F2", 104), "row": ("#F8F2FC", 72),
    "query": ("#FCE7F4", 207), "title": "#58334D", "name": "#342B40",
    "muted": "#50354D", "count": "#792047", "stat": "#49354D",
    "badge": "#E9E4EE", "badge_text": "#4B4051", "track": ("#E8DBEE", 215),
    "bar_top": "#E36A9F", "bar": "#A190D5", "divide": "#D8C6D9",
}
DARK = {
    "base": "#211D30", "panel": ("#171522", 150), "footer": ("#171522", 181), "header": ("#211A2B", 192),
    "border": ("#F5CAEA", 66), "row_top": ("#50334C", 82), "row": ("#322C42", 74),
    "query": ("#2D2134", 185), "title": "#FFF1F9", "name": "#FFF5FC",
    "muted": "#E3C8DF", "count": "#FFD8EE", "stat": "#FFF1F9",
    "badge": "#695C86", "badge_text": "#4B4051", "track": ("#84719B", 100),
    "bar_top": "#F38CBC", "bar": "#B9A8F7", "divide": "#806480",
}
# Missing artwork falls back to a readable skin of the same mode.
FALLBACK = RankTheme("fallback", "", False, 0)
FALLBACK_DARK = RankTheme("fallback-dark", "", True, 0)


@lru_cache(maxsize=4)
def _load_asset(path: Path) -> Image.Image | None:
    try:
        with Image.open(path) as source:
            return source.convert("RGB")
    except (OSError, ValueError):
        return None


def _is_dark_time(now: datetime | None = None) -> bool:
    """06:00–17:59 Beijing time is day; 18:00–05:59 is night.

    An explicitly provided naive datetime represents Beijing local time.
    The production clock is independent of the server's local timezone.
    """
    local = datetime.now(_BEIJING_TZ) if now is None else (
        now.astimezone(_BEIJING_TZ) if now.utcoffset() is not None else now
    )
    minute = local.hour * 60 + local.minute
    def minutes(key):
        h, m = map(int, _settings[key].split(":"))
        return h * 60 + m
    day, night = minutes("poke_background_day_start"), minutes("poke_background_night_start")
    return not (day <= minute < night if day < night else minute >= day or minute < night)


def choose_rank_background(now: datetime | None = None) -> tuple[RankTheme, Image.Image | None]:
    """Rotate only the current time-of-day pool, with independent shuffle bags."""
    with _lock:
        dark = _is_dark_time(now)
        if _settings["poke_background_source"] == "gallery":
            result = _choose_gallery(dark)
            if result is not None:
                return result
            if not _settings["poke_background_fallback"]:
                return (FALLBACK_DARK if dark else FALLBACK), None
        available = [theme for theme in RANK_THEMES
                     if theme.dark == dark and (ASSET_DIR / (theme.asset + ".webp")).is_file()]
        pending = _pending[dark]
        pending[:] = [theme for theme in pending if theme in available]
        # If a previously filled bag ends with a corrupt asset, try a fresh
        # round before giving up. Bound the attempts even if every file is bad.
        rounds = 2 if pending else 1
        bad_assets: set[str] = set()
        for _ in range(rounds):
            if not pending:
                pending.extend(theme for theme in available if theme.asset not in bad_assets)
                random.shuffle(pending)
                if len(pending) > 1 and pending[-1] == _last.get(dark):
                    pending[0], pending[-1] = pending[-1], pending[0]
            while pending:
                theme = pending.pop()
                if theme.asset in bad_assets:
                    continue
                source = _load_asset(ASSET_DIR / (theme.asset + ".webp"))
                if source is not None:
                    _last[dark] = theme
                    return theme, source
                bad_assets.add(theme.asset)
        return (FALLBACK_DARK if dark else FALLBACK), None


def palette(theme: RankTheme) -> dict:
    """Scale only list glass; retain readable header, query and footer surfaces."""
    base = DARK if theme.dark else LIGHT
    key = "poke_background_dark_opacity" if theme.dark else "poke_background_light_opacity"
    with _lock:
        strength = _settings.get(key, 59)
    if strength == 59:
        return dict(base)
    colors = dict(base)
    colors["panel"] = (base["panel"][0], round(255 * strength / 100))
    for layer in ("row", "row_top"):
        color, alpha = base[layer]
        colors[layer] = (color, min(255, round(alpha * strength / 59)))
    return colors


def create_rank_canvas(width: int, height: int, theme: RankTheme, source: Image.Image | None) -> Image.Image:
    """Fit without stretching; very tall rankings extend the theme above the artwork."""
    colors = palette(theme)
    base = Image.new("RGB", (width, height), colors["base"])
    if source is None:
        return base
    natural_h = round(source.height * width / source.width)
    # Keep the character in the picture on short/empty lists; never stretch a face.
    art_height = min(height, natural_h)
    art = ImageOps.fit(source, (width, art_height), method=Image.Resampling.LANCZOS,
                       centering=(0.5, 0.68))
    if theme.tint:
        art = Image.blend(art, Image.new("RGB", art.size, colors["base"]), theme.tint / 255)
    y = height - art_height
    if y:
        fade = Image.new("L", art.size, 255)
        d = ImageDraw.Draw(fade)
        transition = min(art_height, 240)
        for row in range(transition):
            d.line((0, row, width, row), fill=round(255 * row / max(1, transition - 1)))
        base.paste(art, (0, y), fade)
    else:
        base.paste(art)
    return base


def _rgba(color: tuple[str, int]) -> tuple[int, int, int, int]:
    return (*ImageColor.getrgb(color[0]), color[1])


def glass_panel(image: Image.Image, box: tuple[int, int, int, int], radius: int,
                color: tuple[str, int], border: tuple[str, int] | None = None) -> None:
    draw = ImageDraw.Draw(image, "RGBA")
    draw.rounded_rectangle(box, radius=radius, fill=_rgba(color),
                           outline=_rgba(border) if border else None,
                           width=1)


def draw_rank_track(image: Image.Image, box: tuple[int, int, int, int], colors: dict,
                    ratio: float, top: bool) -> None:
    glass_panel(image, box, 6, colors["track"])
    x1, y1, x2, y2 = box
    ImageDraw.Draw(image).rounded_rectangle(
        (x1, y1, x1 + int((x2 - x1) * max(0.06, min(1, ratio))), y2),
        radius=6, fill=colors["bar_top"] if top else colors["bar"])
