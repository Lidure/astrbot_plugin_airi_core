from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

if __package__:
    from .rank_backgrounds import choose_rank_background, create_rank_canvas, palette, glass_panel, draw_rank_track
    from .rank_avatars import paste_circular_avatar
else:
    from rank_backgrounds import choose_rank_background, create_rank_canvas, palette, glass_panel, draw_rank_track
    from rank_avatars import paste_circular_avatar


STATS_CUTOFF_HOUR = 4
RANK_HEADER_HEIGHT = 84


def stats_day_key(now: datetime | None = None, cutoff_hour: int = STATS_CUTOFF_HOUR) -> str:
    """Return the logical stats date, where each day starts at ``cutoff_hour`` local time."""
    moment = now or datetime.now()
    shifted = moment - timedelta(hours=int(cutoff_hour))
    return shifted.date().isoformat()


def stats_week_key(now: datetime | None = None) -> str:
    """Monday 04:00 local time through the following Monday 04:00."""
    day = datetime.fromisoformat(stats_day_key(now)).date()
    return (day - timedelta(days=day.weekday())).isoformat()


def parse_bot_poke_notice(raw_message: Any) -> tuple[str, str] | None:
    if not isinstance(raw_message, dict):
        return None
    if raw_message.get("post_type") != "notice":
        return None
    if raw_message.get("notice_type") != "notify" or raw_message.get("sub_type") != "poke":
        return None
    group_id = raw_message.get("group_id")
    user_id = raw_message.get("user_id")
    target_id = raw_message.get("target_id")
    self_id = raw_message.get("self_id")
    if group_id is None or user_id is None or target_id is None or self_id is None:
        return None
    if str(target_id) != str(self_id) or str(user_id) == str(self_id):
        return None
    return str(group_id), str(user_id)


def extract_onebot_profile_name(payload: Any, *, prefer_card: bool) -> str:
    if not isinstance(payload, dict):
        data = getattr(payload, "data", None)
        if not isinstance(data, dict):
            return ""
    else:
        nested = payload.get("data")
        data = nested if isinstance(nested, dict) else payload
    nickname = str(data.get("nickname") or "").strip()
    card = str(data.get("card") or "").strip()
    if prefer_card and card:
        return card
    return nickname


def privacy_safe_label(user_id: str, preferred_name: str | None = None) -> str:
    name = str(preferred_name or "").strip()
    if name:
        return name
    digest = hashlib.sha256(str(user_id).encode("utf-8")).hexdigest()[:4].upper()
    return f"匿名用户 {digest}"


def _truncate_label(label: str, max_chars: int = 14) -> str:
    label = str(label or "").strip()
    if len(label) <= max_chars:
        return label
    return label[: max_chars - 1] + "…"


class PokeStatsStore:
    def __init__(self, path: str | os.PathLike[str]):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.data = self._load()

    @staticmethod
    def _empty_data() -> dict[str, Any]:
        return {
            "version": 3,
            "weekly": {"key": None, "groups": {}, "partial": True},
            "groups": {},
            "daily": {"key": None, "groups": {}},
            "meta": {"updated_at": None},
        }

    def _load(self) -> dict[str, Any]:
        if not self.path.is_file():
            return self._empty_data()
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            return self._empty_data()
        if not isinstance(loaded, dict):
            return self._empty_data()

        groups = loaded.get("groups")
        if not isinstance(groups, dict):
            groups = {}
        meta = loaded.get("meta")
        if not isinstance(meta, dict):
            meta = {}
        daily = loaded.get("daily")
        if not isinstance(daily, dict):
            daily = {}
        daily_groups = daily.get("groups")
        if not isinstance(daily_groups, dict):
            daily_groups = {}
        daily_key = daily.get("key")
        if daily_key is not None:
            daily_key = str(daily_key)

        weekly = loaded.get("weekly")
        if not isinstance(weekly, dict) or not isinstance(weekly.get("groups"), dict):
            # v2 only retains the latest daily bucket; never infer missing days
            # from the lifetime total. Copy to avoid double incrementing.
            weekly = {"key": None, "groups": {}, "partial": True}
            if daily_key:
                try:
                    day = datetime.fromisoformat(daily_key).date()
                    weekly["key"] = (day - timedelta(days=day.weekday())).isoformat()
                    weekly["groups"] = json.loads(json.dumps(daily_groups))
                except ValueError:
                    pass
        return {
            "version": 3,
            "weekly": weekly,
            "groups": groups,
            "daily": {"key": daily_key, "groups": daily_groups},
            "meta": {"updated_at": meta.get("updated_at")},
        }

    def _save(self) -> None:
        tmp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp_path.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp_path, self.path)

    @staticmethod
    def _increment(groups: dict[str, Any], group_id: str, user_id: str) -> int:
        group = groups.setdefault(group_id, {"users": {}, "total": 0})
        users = group.setdefault("users", {})
        user = users.setdefault(user_id, {"count": 0})
        user["count"] = int(user.get("count", 0)) + 1
        group["total"] = int(group.get("total", 0)) + 1
        return user["count"]

    def _daily_groups_for_write(self, day_key: str) -> dict[str, Any]:
        daily = self.data.setdefault("daily", {"key": None, "groups": {}})
        if daily.get("key") != day_key or not isinstance(daily.get("groups"), dict):
            daily["key"] = day_key
            daily["groups"] = {}
        return daily["groups"]

    def _daily_groups_for_read(self, day_key: str) -> dict[str, Any]:
        daily = self.data.get("daily", {})
        if not isinstance(daily, dict) or daily.get("key") != day_key:
            return {}
        groups = daily.get("groups")
        return groups if isinstance(groups, dict) else {}

    def record(self, group_id: str, user_id: str, *, now: datetime | None = None) -> int:
        group_id = str(group_id)
        user_id = str(user_id)
        moment = now or datetime.now()
        historical_groups = self.data.setdefault("groups", {})
        historical_count = self._increment(historical_groups, group_id, user_id)
        daily_groups = self._daily_groups_for_write(stats_day_key(moment))
        self._increment(daily_groups, group_id, user_id)
        self.data.setdefault("meta", {})["updated_at"] = moment.strftime("%Y-%m-%d %H:%M:%S")
        week_key = stats_week_key(moment)
        weekly = self.data["weekly"]
        if weekly.get("key") != week_key:
            first = weekly.get("key") is None
            weekly = {"key": week_key, "groups": {}, "partial": first}
            self.data["weekly"] = weekly
        self._increment(weekly["groups"], group_id, user_id)
        self.data["version"] = 3
        self._save()
        return historical_count

    def _group_summary(
        self,
        groups: dict[str, Any],
        group_id: str,
        target_user_id: str | None,
        *,
        updated_at: str | None,
        stats_day: str | None = None,
    ) -> dict[str, Any]:
        group = groups.get(str(group_id), {}) if isinstance(groups, dict) else {}
        users = group.get("users", {}) if isinstance(group, dict) else {}
        if not isinstance(users, dict):
            users = {}
        entries = sorted(
            (
                (str(uid), int(info.get("count", 0)))
                for uid, info in users.items()
                if isinstance(info, dict)
            ),
            key=lambda item: (-item[1], item[0]),
        )
        target_count = None
        if target_user_id is not None:
            info = users.get(str(target_user_id), {})
            target_count = int(info.get("count", 0)) if isinstance(info, dict) else 0
        total_pokes = int(group.get("total", 0)) if isinstance(group, dict) else 0
        ranked_groups = sorted(
            (
                (str(gid), int(info.get("total", 0)))
                for gid, info in groups.items()
                if isinstance(info, dict) and int(info.get("total", 0)) > 0
            ),
            key=lambda item: (-item[1], item[0]),
        )
        group_total_rank = next(
            (index for index, (gid, _) in enumerate(ranked_groups, start=1) if gid == str(group_id)),
            None,
        )
        return {
            "entries": entries,
            "total_pokes": total_pokes,
            "unique_users": len(users),
            "target_user_id": str(target_user_id) if target_user_id is not None else None,
            "target_user_count": target_count,
            "updated_at": updated_at,
            "stats_day": stats_day,
            "group_total_rank": group_total_rank,
            "group_total_groups": len(ranked_groups),
        }

    def _global_summary(
        self,
        groups: dict[str, Any],
        target_user_id: str | None,
        *,
        updated_at: str | None,
        stats_day: str | None = None,
    ) -> dict[str, Any]:
        merged: dict[str, int] = {}
        total_pokes = 0
        if not isinstance(groups, dict):
            groups = {}
        for group in groups.values():
            if not isinstance(group, dict):
                continue
            total_pokes += int(group.get("total", 0))
            users = group.get("users", {})
            if not isinstance(users, dict):
                continue
            for uid, info in users.items():
                if isinstance(info, dict):
                    merged[str(uid)] = merged.get(str(uid), 0) + int(info.get("count", 0))
        entries = sorted(merged.items(), key=lambda item: (-item[1], item[0]))
        target_count = merged.get(str(target_user_id), 0) if target_user_id is not None else None
        return {
            "entries": entries,
            "total_pokes": total_pokes,
            "unique_users": len(merged),
            "target_user_id": str(target_user_id) if target_user_id is not None else None,
            "target_user_count": target_count,
            "updated_at": updated_at,
            "stats_day": stats_day,
        }

    @staticmethod
    def _group_leaderboard_summary(
        groups: dict[str, Any],
        *,
        updated_at: str | None,
        stats_day: str | None = None,
    ) -> dict[str, Any]:
        """Rank groups by total bot-directed pokes, without changing stored data."""
        groups = groups if isinstance(groups, dict) else {}
        entries = [
            (str(group_id), int(info.get("total", 0)))
            for group_id, info in groups.items()
            if isinstance(info, dict) and int(info.get("total", 0)) > 0
        ]
        # Numeric group IDs have stable natural-order tie breaking.
        entries.sort(
            key=lambda item: (
                -item[1],
                (0, int(item[0])) if item[0].isdigit() else (1, item[0]),
            )
        )
        return {
            "entries": entries,
            "total_pokes": sum(count for _, count in entries),
            "total_groups": len(entries),
            "updated_at": updated_at,
            "stats_day": stats_day,
        }

    def _weekly_summary(self, summarize, *args, now=None):
        key = stats_week_key(now)
        weekly = self.data.get("weekly", {})
        current = weekly.get("key") == key
        groups = weekly.get("groups", {}) if current else {}
        result = summarize(groups, *args,
                           updated_at=self.data.get("meta", {}).get("updated_at") if groups else None)
        result.update(stats_week=key, is_weekly=True,
                      week_partial=bool(weekly.get("partial", True)) if current else weekly.get("key") is None)
        return result

    def weekly_group_summary(self, group_id, target_user_id=None, *, now=None):
        return self._weekly_summary(self._group_summary, group_id, target_user_id, now=now)

    def weekly_global_summary(self, target_user_id=None, *, now=None):
        return self._weekly_summary(self._global_summary, target_user_id, now=now)

    def weekly_group_leaderboard(self, *, now=None):
        return self._weekly_summary(self._group_leaderboard_summary, now=now)

    def historical_group_leaderboard(self) -> dict[str, Any]:
        """Across-group cumulative ranking, including all legacy historical counts."""
        return self._group_leaderboard_summary(
            self.data.get("groups", {}),
            updated_at=self.data.get("meta", {}).get("updated_at"),
        )

    def daily_group_leaderboard(
        self, *, now: datetime | None = None
    ) -> dict[str, Any]:
        """Across-group leaderboard using the existing 04:00 logical day."""
        key = stats_day_key(now)
        groups = self._daily_groups_for_read(key)
        return self._group_leaderboard_summary(
            groups,
            updated_at=self.data.get("meta", {}).get("updated_at") if groups else None,
            stats_day=key,
        )

    def group_summary(self, group_id: str, target_user_id: str | None = None) -> dict[str, Any]:
        return self._group_summary(
            self.data.get("groups", {}),
            group_id,
            target_user_id,
            updated_at=self.data.get("meta", {}).get("updated_at"),
        )

    def global_summary(self, target_user_id: str | None = None) -> dict[str, Any]:
        return self._global_summary(
            self.data.get("groups", {}),
            target_user_id,
            updated_at=self.data.get("meta", {}).get("updated_at"),
        )

    def daily_group_summary(
        self,
        group_id: str,
        target_user_id: str | None = None,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        key = stats_day_key(now)
        groups = self._daily_groups_for_read(key)
        updated_at = self.data.get("meta", {}).get("updated_at") if groups else None
        return self._group_summary(
            groups,
            group_id,
            target_user_id,
            updated_at=updated_at,
            stats_day=key,
        )

    def daily_global_summary(
        self,
        target_user_id: str | None = None,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        key = stats_day_key(now)
        groups = self._daily_groups_for_read(key)
        updated_at = self.data.get("meta", {}).get("updated_at") if groups else None
        return self._global_summary(
            groups,
            target_user_id,
            updated_at=updated_at,
            stats_day=key,
        )


_rank_font_path: Path | None = None
# Maiyuan has a smaller visible glyph area than the original Noto CJK.
ROUNDED_FONT_SCALE = 1.12


def configure_rank_font(data_dir: Path) -> None:
    """Use the optional plugin-local rounded font, not global system fonts."""
    global _rank_font_path
    shared = Path(data_dir).parent / "airi_shared" / "fonts" / "KNMaiyuan-Regular.ttf"
    _rank_font_path = shared if shared.is_file() else Path(data_dir) / "fonts" / "KNMaiyuan-Regular.ttf"
    _load_rounded_font.cache_clear()


@lru_cache(maxsize=32)
def _load_rounded_font(path: str, size: int):
    return ImageFont.truetype(path, size=size)


def _load_font(size: int, bold: bool = False, text: str | None = None):
    """Use a rounded face when installed; preserve the original fallback."""
    if _rank_font_path is not None:
        try:
            font = _load_rounded_font(str(_rank_font_path), max(1, round(size * ROUNDED_FONT_SCALE)))
            if text is not None:
                missing = font.getmask("\U0010ffff")
                signature = (missing.size, bytes(missing))
                for char in set(text):
                    if char.isspace():
                        continue
                    mask = font.getmask(char)
                    if not mask.getbbox() or (mask.size, bytes(mask)) == signature:
                        return _load_system_font(size, bold)
            return font
        except (OSError, ValueError):
            pass
    return _load_system_font(size, bold)


@lru_cache(maxsize=32)
def _load_system_font(size: int, bold: bool = False):
    candidates = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc" if bold else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJKSC-Bold.otf" if bold else "/usr/share/fonts/opentype/noto/NotoSansCJKSC-Regular.otf",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _rounded_gradient(image: Image.Image, box, start_color, end_color, radius: int) -> None:
    x1, y1, x2, y2 = box
    width = max(1, x2 - x1)
    height = max(1, y2 - y1)
    gradient = Image.new("RGB", (width, height), start_color)
    gd = ImageDraw.Draw(gradient)
    s = tuple(int(start_color[i:i+2], 16) for i in (1, 3, 5))
    e = tuple(int(end_color[i:i+2], 16) for i in (1, 3, 5))
    for x in range(width):
        t = x / max(1, width - 1)
        c = tuple(round(s[i] + (e[i] - s[i]) * t) for i in range(3))
        gd.line((x, 0, x, height), fill=c)
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, width - 1, height - 1), radius=radius, fill=255)
    image.paste(gradient, (x1, y1), mask)


def center_text_xy(draw: ImageDraw.ImageDraw, text: str, font: Any, center: tuple[float, float]) -> tuple[float, float]:
    """Return a draw.text origin that visually centers the glyph bbox on ``center``."""
    bbox = draw.textbbox((0, 0), text, font=font)
    width = bbox[2] - bbox[0]
    height = bbox[3] - bbox[1]
    return (
        center[0] - width / 2 - bbox[0],
        center[1] - height / 2 - bbox[1],
    )



def format_rank_updated_label(updated_at: Any, *, now: datetime | None = None) -> str:
    """Format ranking update time compactly without hiding an older date."""
    text = str(updated_at or "").strip()
    if not text:
        return "暂无记录"
    try:
        moment = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return f"更新 {text}"
    current = now or datetime.now()
    if moment.date() == current.date():
        return f"更新 {moment:%H:%M}"
    return f"更新 {moment:%m-%d %H:%M}"


def _draw_fitted_header_text(
    draw: ImageDraw.ImageDraw, text: str, x: int, y: int,
    max_width: int, size: int, min_size: int, color: str, *, bold: bool = False,
    center_y: bool = False,
) -> None:
    """Fit actual glyph bounds to the reserved text area (rather than character count)."""
    text = str(text).replace("\n", " ").replace("\r", " ")
    for font_size in range(size, min_size - 1, -1):
        font = _load_font(font_size, bold, text)
        bbox = draw.textbbox((0, 0), text, font=font)
        if bbox[2] - bbox[0] <= max_width:
            break
    else:
        bbox = draw.textbbox((0, 0), text + "…", font=font)
        while text and bbox[2] - bbox[0] > max_width:
            text = text[:-1]
            bbox = draw.textbbox((0, 0), text + "…", font=font)
        text += "…"
    if center_y:
        y -= (bbox[3] - bbox[1]) // 2
    draw.text((x - bbox[0], y - bbox[1]), text, font=font, fill=color)


def draw_rank_header(
    image: Image.Image, box: tuple[int, int, int, int], *,
    title: str, subtitle: str, updated_at: Any, colors: dict | None = None,
    stats: list[str] | None = None,
) -> None:
    """Compact, single-line title shared by personal and group Poke rankings.

    The title already identifies the period and scope. The legacy subtitle
    and update time remain accepted for API compatibility, but are not drawn.
    """
    left, top, right, bottom = box
    if colors is None:
        _rounded_gradient(image, box, "#FFE8F1", "#E5DFFF", 22)
        title_color = "#57334E"
    else:
        glass_panel(image, box, 22, colors["header"], colors["border"])
        title_color = colors["title"]
    x = left + 30
    draw = ImageDraw.Draw(image)
    center = (top + bottom) // 2
    edge = right - 24
    # Right-aligned compact chips, with bounded widths and reserved title space.
    labels = list(stats or [])[:3]
    if labels:
        # Reserve the complete title at a legible size; allocate remaining width
        # according to actual label lengths, not equal-width columns.
        title_font = _load_font(28, True, title)
        title_bbox = draw.textbbox((0, 0), title, font=title_font)
        budget = max(0, edge - x - (title_bbox[2] - title_bbox[0]) - 20 - 10 * len(labels))
        for size in range(24, 15, -1):
            fonts = [_load_font(size, True, label) for label in labels]
            widths = [max(96, draw.textbbox((0, 0), label, font=font)[2] -
                          draw.textbbox((0, 0), label, font=font)[0] + 28)
                      for label, font in zip(labels, fonts)]
            if sum(widths) <= budget:
                break
        if sum(widths) > budget:
            # Exceptional very large counters may need fitting, but normal
            # statistics retain their complete descriptive labels.
            widths = [max(56, int(w * budget / sum(widths))) for w in widths]
        for label, chip_width in reversed(list(zip(labels, widths))):
            chip_left = edge - chip_width
            if colors is not None:
                glass_panel(image, (chip_left, center - 24, edge, center + 24), 17,
                            colors["row_top"], colors["border"])
            else:
                draw.rounded_rectangle((chip_left, center - 24, edge, center + 24),
                                       radius=17, fill="#FFF5FA")
            _draw_fitted_header_text(draw, label, chip_left + 14, center,
                                     chip_width - 28, size, 16, title_color,
                                     bold=True, center_y=True)
            edge = chip_left - 10
    _draw_fitted_header_text(draw, title, x, center,
                             edge - x - (12 if labels else 6), 36, 24, title_color,
                             bold=True, center_y=True)


def draw_rank_count(draw, text, right, center_y, max_width, color):
    """Right-align the count while keeping the progress track unobstructed."""
    for size in range(27, 0, -1):
        font = _load_font(size, True, text)
        box = draw.textbbox((0, 0), text, font=font)
        if box[2] - box[0] <= max_width:
            break
    draw.text((right - box[2], center_y - (box[3] + box[1]) // 2),
              text, font=font, fill=color)


def build_rank_footer_stats(summary: dict[str, Any], rank_limit: int) -> list[tuple[str, str]]:
    """Build the three compact footer stats shown on ranking cards."""
    total = int(summary.get("total_pokes", 0))
    unique = int(summary.get("unique_users", 0))
    daily = bool(summary.get("is_daily", False))
    global_scope = bool(summary.get("is_global_scope", False))
    total_label = "本周被戳" if summary.get("is_weekly") else ("今日被戳" if daily else "历史被戳")

    if not global_scope:
        rank = summary.get("group_total_rank")
        group_count = int(summary.get("group_total_groups", 0))
        rank_value = (
            f"第 {int(rank)} / {group_count}"
            if rank is not None and group_count > 0
            else "暂无排名"
        )
        third = ("群排名", rank_value)
    else:
        shown = min(len(summary.get("entries", [])), max(1, int(rank_limit)))
        third = ("榜单显示", f"{shown} 人")

    return [
        (total_label, f"{total} 次"),
        ("参与用户", f"{unique} 人"),
        third,
    ]

def build_rank_header_stats(summary: dict[str, Any], *, group_board: bool = False) -> list[str]:
    """Retain useful totals; omit redundant period and visible-row count."""
    total = int(summary.get("total_pokes", 0))
    if group_board:
        return [f"被戳总数 {total:,} 次", f"参与群聊 {int(summary.get('total_groups', 0)):,} 群"]
    labels = [f"被戳总数 {total:,} 次", f"参与用户 {int(summary.get('unique_users', 0)):,} 人"]
    if not summary.get("is_global_scope"):
        rank = summary.get("group_total_rank")
        groups = int(summary.get("group_total_groups", 0))
        labels.append(f"群排名 {int(rank)}/{groups}" if rank is not None and groups > 0 else "群排名 暂无")
    return labels


def render_poke_rank_image(
    output_path: str | os.PathLike[str],
    *,
    title: str,
    subtitle: str,
    summary: dict[str, Any],
    rank_limit: int = 15,
    avatar_paths: dict[str, str | None] | None = None,
) -> Path:
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    entries = list(summary.get("entries", []))[: max(1, int(rank_limit))]
    target_user_id = summary.get("target_user_id")
    target_user_count = summary.get("target_user_count")
    display_names = summary.get("display_names") or {}

    width = 960
    top_margin = 32
    header_h = RANK_HEADER_HEIGHT
    row_h = 76
    list_h = max(160, 28 + len(entries) * row_h)
    query_h = 86 if target_user_id else 0
    gap = 20
    height = top_margin + header_h + gap + list_h + (gap + query_h if query_h else 0) + 32

    theme, source = choose_rank_background()
    colors = palette(theme)
    image = create_rank_canvas(width, height, theme, source)
    draw = ImageDraw.Draw(image)

    left, right = 34, width - 34
    header_box = (left, top_margin, right, top_margin + header_h)
    draw_rank_header(image, header_box, title=title, subtitle=subtitle,
                     updated_at=summary.get("updated_at"), colors=colors,
                     stats=build_rank_header_stats(summary))

    small_font = _load_font(18, False)
    rank_font = _load_font(21, True)
    body_font = _load_font(25, True)

    list_top = top_margin + header_h + gap
    glass_panel(image, (left, list_top, right, list_top + list_h), 28, colors["panel"], colors["border"])

    if not entries:
        empty_font = _load_font(25, True)
        hint_font = _load_font(20, False)
        draw.text((left + 48, list_top + 50), "还没有 Poke 记录", font=empty_font, fill=colors["name"])
        draw.text((left + 48, list_top + 94), "快来戳一戳，让排行榜热闹起来吧～", font=hint_font, fill=colors["muted"])
    else:
        max_count = max(int(count) for _, count in entries) or 1
        medal_fills = ("#F8C95F", "#C8CFDE", "#DCA47B")
        for index, (user_id, count) in enumerate(entries, start=1):
            y = list_top + 18 + (index - 1) * row_h
            row_box = (left + 20, y, right - 20, y + 60)
            glass_panel(image, row_box, 19, colors["row_top"] if index <= 3 else colors["row"])

            badge_x = left + 42
            badge_y = y + 10
            badge_fill = medal_fills[index - 1] if index <= 3 else colors["badge"]
            draw.ellipse((badge_x, badge_y, badge_x + 40, badge_y + 40), fill=badge_fill)
            rank_text = str(index)
            rank_xy = center_text_xy(
                draw, rank_text, rank_font, (badge_x + 20, badge_y + 20)
            )
            draw.text(rank_xy, rank_text, font=rank_font, fill=colors["badge_text"] if index <= 3 or not theme.dark else colors["title"])

            display_name = privacy_safe_label(user_id, display_names.get(str(user_id)))
            if avatar_paths is not None:
                paste_circular_avatar(image, avatar_paths.get(str(user_id)),
                                      (left + 94, y + 8, left + 138, y + 52))
                x = left + 150
                display_name = _truncate_label(display_name, 10)
            else:
                x = left + 102
                display_name = _truncate_label(display_name)
            _draw_fitted_header_text(draw, display_name, x, y + 30,
                                     left + 420 - x - 14, 25, 18,
                                     colors["name"], bold=True, center_y=True)

            bar_left = left + 420
            bar_right = right - 150
            bar_y = y + 24
            draw_rank_track(image, (bar_left, bar_y, bar_right, bar_y + 12),
                            colors, int(count) / max_count, index <= 3)

            count_text = f"{int(count)} 次"
            draw_rank_count(draw, count_text, right - 44, y + 30,
                            right - 44 - bar_right - 6, colors["count"])

    current_y = list_top + list_h + gap

    if target_user_id:
        glass_panel(image, (left, current_y, right, current_y + query_h), 24,
                    colors["query"], colors["border"])
        draw.text((left + 30, current_y + 20), "个人查询", font=small_font, fill=colors["muted"])
        target_name = privacy_safe_label(target_user_id, display_names.get(str(target_user_id)))
        if avatar_paths is not None:
            paste_circular_avatar(image, avatar_paths.get(str(target_user_id)),
                                  (left + 142, current_y + 19, left + 190, current_y + 67))
            target_name = _truncate_label(target_name, 12)
        else:
            target_name = _truncate_label(target_name, 16)
        query_text = f"{target_name}  累计 {int(target_user_count or 0)} 次"
        query_font = _load_font(25, True, query_text)
        qb = draw.textbbox((0, 0), query_text, font=query_font)
        x = left + 205 if avatar_paths is not None else max(left + 142, right - 30 - (qb[2] - qb[0]))
        _draw_fitted_header_text(draw, query_text, x, current_y + query_h // 2,
                                 right - 30 - x, 25, 18, colors["count"],
                                 bold=True, center_y=True)

    temp_output = output.with_name(output.stem + ".tmp" + output.suffix)
    image.save(temp_output, format="PNG", optimize=True)
    os.replace(temp_output, output)
    return output
