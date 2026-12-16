from __future__ import annotations

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Awaitable, Callable

from PIL import Image, ImageDraw

if __package__:
    from .rank_backgrounds import choose_rank_background, create_rank_canvas, palette, glass_panel, draw_rank_track
    from .avatar_cache import QqAvatarCache, qq_group_avatar_url
    from .rank_avatars import paste_circular_avatar
    from .poke_stats import (
        RANK_HEADER_HEIGHT,
        _load_font,
        _draw_fitted_header_text,
        _truncate_label,
        center_text_xy,
        draw_rank_header,
        build_rank_header_stats,
    )
else:
    from rank_backgrounds import choose_rank_background, create_rank_canvas, palette, glass_panel, draw_rank_track
    from avatar_cache import QqAvatarCache, qq_group_avatar_url
    from rank_avatars import paste_circular_avatar
    from poke_stats import (
        RANK_HEADER_HEIGHT,
        _load_font,
        _draw_fitted_header_text,
        _truncate_label,
        center_text_xy,
        draw_rank_header,
        build_rank_header_stats,
    )


def extract_onebot_group_names(payload: Any) -> dict[str, str]:
    """Accept get_group_list and get_group_info result envelopes."""
    if isinstance(payload, dict):
        payload = payload.get("data", payload)
        if isinstance(payload, dict):
            if "group_id" in payload:
                payload = [payload]
            else:
                payload = payload.get("groups", payload.get("group_list", []))
    if not isinstance(payload, list):
        return {}

    names: dict[str, str] = {}
    for group in payload:
        if not isinstance(group, dict):
            continue
        group_id = group.get("group_id")
        name = str(group.get("group_name") or "").strip().replace("\n", " ")
        if group_id is not None and name:
            names[str(group_id)] = name
    return names


async def resolve_group_display_names(
    call_action: Callable[..., Awaitable[Any]] | None,
    group_ids: list[str],
) -> dict[str, str]:
    """Resolve only visible group names; never rely on user QQ profile APIs."""
    if not callable(call_action) or not group_ids:
        return {}
    ids = list(dict.fromkeys(str(gid) for gid in group_ids))
    names: dict[str, str] = {}
    try:
        names = extract_onebot_group_names(await call_action("get_group_list"))
    except Exception:
        pass

    missing = [gid for gid in ids if gid not in names and gid.isdigit()]
    semaphore = asyncio.Semaphore(5)

    async def resolve_one(gid: str) -> tuple[str, str]:
        async with semaphore:
            try:
                payload = await call_action(
                    "get_group_info", group_id=int(gid), no_cache=False
                )
                return gid, extract_onebot_group_names(payload).get(gid, "")
            except Exception:
                return gid, ""

    if missing:
        for gid, name in await asyncio.gather(*(resolve_one(gid) for gid in missing)):
            if name:
                names[gid] = name
    return {gid: names[gid] for gid in ids if names.get(gid)}


def render_group_rank_image(
    output_path: str | os.PathLike[str],
    *,
    title: str,
    subtitle: str,
    summary: dict[str, Any],
    rank_limit: int = 15,
    avatar_cache: QqAvatarCache | None = None,
) -> Path:
    """Render a group leaderboard with cached circular QQ group portraits."""
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    entries = list(summary.get("entries", []))[:max(1, int(rank_limit))]
    display_names = summary.get("display_names") or {}

    # Only fetch visible groups, in a bounded thread pool. Cache is isolated
    # from the user QQ avatar cache to avoid collisions between IDs.
    avatar_paths: dict[str, str | None] = {}
    if entries:
        cache = avatar_cache or QqAvatarCache(
            output.parent / "group_avatar_cache",
            url_builder=qq_group_avatar_url,
        )
        group_ids = [str(group_id) for group_id, _ in entries]

        def fetch_one(group_id: str) -> str | None:
            try:
                return cache.get(group_id)
            except Exception:
                return None

        with ThreadPoolExecutor(
            max_workers=min(5, len(group_ids)), thread_name_prefix="airi-group-avatar"
        ) as executor:
            avatar_paths = dict(zip(group_ids, executor.map(fetch_one, group_ids)))

    width = 960
    left, right = 34, 926
    top = 32
    header_h, gap, row_h = RANK_HEADER_HEIGHT, 20, 76
    list_h = max(160, 28 + len(entries) * row_h)
    list_top = top + header_h + gap
    height = list_top + list_h + 32

    theme, source = choose_rank_background()
    colors = palette(theme)
    image = create_rank_canvas(width, height, theme, source)
    draw = ImageDraw.Draw(image)
    draw_rank_header(image, (left, top, right, top + header_h), title=title,
                     subtitle=subtitle, updated_at=summary.get("updated_at"), colors=colors,
                     stats=build_rank_header_stats(summary, group_board=True))

    subtitle_font = _load_font(20)
    small_font = _load_font(18)
    rank_font = _load_font(21, True)
    name_font = _load_font(25, True)
    count_font = _load_font(27, True)

    glass_panel(image, (left, list_top, right, list_top + list_h), 28,
                colors["panel"], colors["border"])

    if not entries:
        draw.text(
            (left + 48, list_top + 50), "暂无群聊 Poke 记录",
            font=name_font, fill=colors["name"]
        )
        draw.text(
            (left + 48, list_top + 94), "有人在群聊中戳 Bot 后就会出现排名～",
            font=subtitle_font, fill=colors["muted"]
        )
    else:
        medals = ("#F8C95F", "#C8CFDE", "#DCA47B")
        max_count = max(int(count) for _, count in entries) or 1
        for position, (raw_group_id, raw_count) in enumerate(entries, start=1):
            group_id = str(raw_group_id)
            count = int(raw_count)
            y = list_top + 18 + (position - 1) * row_h
            glass_panel(image, (left + 20, y, right - 20, y + 60), 19,
                        colors["row_top"] if position <= 3 else colors["row"])
            circle_x = left + 42
            circle_y = y + 10
            draw.ellipse(
                (circle_x, circle_y, circle_x + 40, circle_y + 40),
                fill=medals[position - 1] if position <= 3 else colors["badge"]
            )
            x, rank_y = center_text_xy(
                draw, str(position), rank_font, (circle_x + 20, circle_y + 20)
            )
            draw.text((x, rank_y), str(position), font=rank_font, fill=colors["badge_text"] if position <= 3 or not theme.dark else colors["title"])

            paste_circular_avatar(
                image,
                avatar_paths.get(group_id),
                (left + 110, y + 8, left + 154, y + 52),
            )

            name = str(display_names.get(group_id) or "").strip()
            if not name:
                name = "未知群聊"
            _draw_fitted_header_text(draw, _truncate_label(name, 14),
                                     left + 170, y + 20, 380, 25, 18,
                                     colors["name"], bold=True, center_y=True)
            _draw_fitted_header_text(draw, f"群号 {group_id}", left + 172,
                                     y + 44, 380, 18, 14,
                                     colors["muted"], center_y=True)

            bar_left, bar_right = left + 565, right - 148
            draw_rank_track(image, (bar_left, y + 25, bar_right, y + 37),
                            colors, count / max_count, position <= 3)
            text = f"{count} 次"
            cb = draw.textbbox((0, 0), text, font=count_font)
            draw.text(
                (right - 44 - cb[2], y + 30 - (cb[3] + cb[1]) // 2),
                text, font=count_font, fill=colors["count"]
            )

    temp_output = output.with_name(output.stem + ".tmp" + output.suffix)
    image.save(temp_output, format="PNG", optimize=True)
    os.replace(temp_output, output)
    return output
