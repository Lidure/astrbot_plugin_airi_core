from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

if __package__:
    from .avatar_cache import QqAvatarCache
    from .poke_stats import render_poke_rank_image as _render_base_rank_image
else:
    from avatar_cache import QqAvatarCache
    from poke_stats import render_poke_rank_image as _render_base_rank_image


def _resolve_visible_avatars(
    entries: list[tuple[Any, Any]], cache: QqAvatarCache
) -> dict[str, str | None]:
    user_ids = [str(user_id) for user_id, _ in entries]
    if not user_ids:
        return {}
    workers = min(5, len(user_ids))
    with ThreadPoolExecutor(
        max_workers=workers, thread_name_prefix="airi-avatar"
    ) as executor:
        paths = list(executor.map(cache.get, user_ids))
    return dict(zip(user_ids, paths))


def render_poke_rank_image(
    output_path: str | os.PathLike[str],
    *,
    title: str,
    subtitle: str,
    summary: dict[str, Any],
    rank_limit: int = 15,
    avatar_cache: QqAvatarCache | None = None,
) -> Path:
    """Resolve visible avatars first and draw them directly into the themed card."""
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    entries = list(summary.get("entries", []))[: max(1, int(rank_limit))]
    avatar_paths = None
    if entries:
        cache = avatar_cache or QqAvatarCache(output.parent / "avatar_cache")
        avatar_paths = _resolve_visible_avatars(entries, cache)
        target_user_id = summary.get("target_user_id")
        if target_user_id is not None:
            target_user_id = str(target_user_id)
            if target_user_id not in avatar_paths:
                avatar_paths[target_user_id] = cache.get(target_user_id)

    return _render_base_rank_image(
        output, title=title, subtitle=subtitle, summary=summary,
        rank_limit=rank_limit, avatar_paths=avatar_paths,
    )
