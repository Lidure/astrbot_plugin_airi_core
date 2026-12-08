"""Offline, reusable illustrated Poke leaderboard skins."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from threading import Lock
import random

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
                   "retro-swimsuit", "retro-rose-stage")),
    *(RankTheme(f"dark-{name}", f"dark-{name}", True, 15)
      for name in ("star", "lantern", "concert", "rain", "reading",
                   "tea", "moon", "cat", "convenience", "sketchbook",
                   "bus", "balcony", "diner", "station", "retro-wine", "retro-slate",
                   "retro-seabreeze", "retro-festival", "retro-terrace",
                   "retro-catmaid", "retro-catplush", "retro-oldstreet", "retro-greenhouse",
                   "retro-gala", "retro-jk")),
)
ASSET_DIR = Path(__file__).resolve().parent / "assets" / "rank_backgrounds"
_lock = Lock()
_pending: dict[bool, list[RankTheme]] = {False: [], True: []}
_last: dict[bool, RankTheme] = {}
_BEIJING_TZ = timezone(timedelta(hours=8))

# The panels are translucent, while the text and avatars are opaque.
LIGHT = {
    "base": "#FFF3F9", "panel": ("#FFFFFF", 188), "header": ("#FCE9F4", 207),
    "border": ("#FFFFFF", 214), "row_top": ("#FFE7F2", 131), "row": ("#F8F2FC", 100),
    "query": ("#FCE7F4", 207), "title": "#58334D", "name": "#342B40",
    "muted": "#6E536C", "count": "#A32865", "stat": "#49354D",
    "badge": "#E9E4EE", "badge_text": "#4B4051", "track": ("#E8DBEE", 215),
    "bar_top": "#E36A9F", "bar": "#A190D5", "divide": "#D8C6D9",
}
DARK = {
    "base": "#211D30", "panel": ("#171522", 181), "header": ("#211A2B", 200),
    "border": ("#F5CAEA", 66), "row_top": ("#50334C", 99), "row": ("#322C42", 104),
    "query": ("#2D2134", 185), "title": "#FFF1F9", "name": "#FFF5FC",
    "muted": "#E3C8DF", "count": "#FFB4DC", "stat": "#FFF1F9",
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
    return local.hour < 6 or local.hour >= 18


def choose_rank_background(now: datetime | None = None) -> tuple[RankTheme, Image.Image | None]:
    """Rotate only the current time-of-day pool, with independent shuffle bags."""
    dark = _is_dark_time(now)
    with _lock:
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
    return DARK if theme.dark else LIGHT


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
