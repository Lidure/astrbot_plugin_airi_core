"""Grouped Airi Core configuration with a one-time migration of flat plugin settings.

AstrBot stores `type: object` groups as nested dicts. Retain invisible legacy
schema entries for one release to copy previously customized values safely.
"""
from __future__ import annotations

from typing import Any

PATHS = {
    "auto_accept_group_invite": ("request_settings", "auto_accept_group_invite"),
    "group_guard_auto_blacklist": ("group_guard", "auto_blacklist"),
    "group_guard_reject_reentry": ("group_guard", "reject_reentry"),
    "group_guard_notify_admin": ("group_guard", "notify_admin"),
    "sticker_trigger_enabled": ("chat_settings", "sticker_trigger_enabled"),
    "sticker_trigger_count": ("chat_settings", "sticker_trigger_count"),
    "sticker_trigger_command": ("chat_settings", "sticker_trigger_command"),
    "sticker_trigger_interval_sec": ("chat_settings", "sticker_trigger_interval_sec"),
    "sticker_trigger_cooldown_sec": ("chat_settings", "sticker_trigger_cooldown_sec"),
    "sticker_trigger_probability": ("chat_settings", "sticker_trigger_probability"),
    "sticker_trigger_groups": ("chat_settings", "sticker_trigger_groups"),
    "sticker_trigger_cross_users": ("chat_settings", "sticker_trigger_cross_users"),

    "image_summary_enabled": ("chat_settings", "image_summary_enabled"),
    "image_summary_probability": ("chat_settings", "image_summary_probability"),
    "image_summary_rules": ("chat_settings", "image_summary_rules"),
    "self_mention_wakeup_enabled": ("chat_settings","self_mention_wakeup_enabled"),
    "self_mention_group_whitelist": ("chat_settings", "self_mention_group_whitelist"),
    "self_mention_private_whitelist": ("chat_settings", "self_mention_private_whitelist"),
    "at_command_suppress_llm_enabled": ("chat_settings", "at_command_suppress_llm_enabled"),
    "at_command_external_rules": ("chat_settings", "at_command_external_rules"),
    "ignore_official_qq_bots_enabled": ("chat_settings", "ignore_official_qq_bots_enabled"),
    "keyword_wakeup_enabled": ("chat_settings", "keyword_wakeup_enabled"),
    "keyword_wakeup_private_enabled": ("chat_settings", "keyword_wakeup_private_enabled"),
    "keyword_wakeup_words": ("chat_settings", "keyword_wakeup_words"),
    "keyword_wakeup_mode": ("chat_settings", "keyword_wakeup_mode"),
    "keyword_wakeup_group_whitelist": ("chat_settings", "keyword_wakeup_group_whitelist"),
    "keyword_wakeup_user_whitelist": ("chat_settings", "keyword_wakeup_user_whitelist"),
    "mention_tool_enabled": ("chat_settings","mention_tool_enabled"),
    "mute_tool_enabled": ("moderation_settings","mute_tool_enabled"),
    "mute_duration_min": ("moderation_settings","mute_duration_min"),
    "mute_duration_max": ("moderation_settings","mute_duration_max"),
    "welcome_enabled": ("welcome_settings","welcome_enabled"),
    "welcome_message": ("welcome_settings","welcome_message"),
    "welcome_images": ("welcome_settings","welcome_images"),
    "auto_accept_friend_request": ("request_settings","auto_accept_friend_request"),
    "friend_welcome_enabled": ("request_settings", "friend_welcome_enabled"),
    "request_approval_enabled": ("request_settings","request_approval_enabled"),
    "request_approval_qq": ("request_settings","request_approval_qq"),
    "poke_stats_enabled": ("poke_settings","poke_stats_enabled"),
    "poke_rank_max_limit": ("poke_settings","poke_rank_max_limit"),
    "poke_background_source": ("poke_settings", "poke_background_source"),
    "poke_background_light_opacity": ("poke_settings", "poke_background_light_opacity"),
    "poke_background_dark_opacity": ("poke_settings", "poke_background_dark_opacity"),
    "poke_background_light_category": ("poke_settings", "poke_background_light_category"),
    "poke_background_dark_category": ("poke_settings", "poke_background_dark_category"),
    "poke_background_day_start": ("poke_settings", "poke_background_day_start"),
    "poke_background_night_start": ("poke_settings", "poke_background_night_start"),
    "poke_background_fallback": ("poke_settings", "poke_background_fallback"),
    "poke_background_avoid_repeat": ("poke_settings", "poke_background_avoid_repeat"),
    "qzone_auto_like_enabled": ("qzone_settings","qzone_auto_like_enabled"),
    "qzone_poll_interval_sec": ("qzone_settings","qzone_poll_interval_sec"),
    "qzone_max_likes_per_cycle": ("qzone_settings","qzone_max_likes_per_cycle"),
    "qzone_dry_run": ("qzone_settings","advanced","qzone_dry_run"),
    "qzone_owner_qq": ("qzone_settings","advanced","qzone_owner_qq"),
    "qzone_friend_batch_size": ("qzone_settings","advanced","qzone_friend_batch_size"),
    "qzone_feed_count": ("qzone_settings","advanced","qzone_feed_count"),
    "qzone_delay_min_sec": ("qzone_settings","advanced","qzone_delay_min_sec"),
    "qzone_delay_max_sec": ("qzone_settings","advanced","qzone_delay_max_sec"),
}
NEW_DEFAULTS = {
    "auto_accept_group_invite": False,
    "group_guard_auto_blacklist": True,
    "group_guard_reject_reentry": True,
    "group_guard_notify_admin": True,
    "sticker_trigger_enabled": False,
    "sticker_trigger_count": 5,
    "sticker_trigger_command": '/抽表情',
    "sticker_trigger_interval_sec": 60,
    "sticker_trigger_cooldown_sec": 30,
    "sticker_trigger_probability": 100,
    "sticker_trigger_groups": [],
    "sticker_trigger_cross_users": True,

    "image_summary_enabled": False,
    "image_summary_probability": 100,
    "image_summary_rules": ["[Airi 的图片]|1", "[Airi 的表情包]|1"],
    "self_mention_wakeup_enabled": True,
    "self_mention_group_whitelist": [],
    "self_mention_private_whitelist": [],
    "at_command_suppress_llm_enabled": True,
    "at_command_external_rules": [],
    "ignore_official_qq_bots_enabled": True,
    "keyword_wakeup_enabled": False,
    "keyword_wakeup_private_enabled": False,
    "keyword_wakeup_words": [],
    "keyword_wakeup_mode": "contains",
    "keyword_wakeup_group_whitelist": [],
    "keyword_wakeup_user_whitelist": [],
    "mention_tool_enabled": True,
    "mute_tool_enabled": False,
    "mute_duration_min": 1,
    "mute_duration_max": 10,
    "welcome_enabled": False,
    "welcome_message": "你好！我是 Airi，很高兴加入这个群聊！",
    "welcome_images": [],
    "auto_accept_friend_request": False,
    "friend_welcome_enabled": False,
    "request_approval_enabled": False,
    "request_approval_qq": "",
    "poke_stats_enabled": True,
    "poke_rank_max_limit": 100,
    "poke_background_source": 'gallery',
    "poke_background_light_opacity": 59,
    "poke_background_dark_opacity": 59,
    "poke_background_light_category": 'AI绘图亮',
    "poke_background_dark_category": 'AI绘图暗',
    "poke_background_day_start": '06:00',
    "poke_background_night_start": '18:00',
    "poke_background_fallback": True,
    "poke_background_avoid_repeat": True,
    "qzone_auto_like_enabled": False,
    "qzone_poll_interval_sec": 300,
    "qzone_max_likes_per_cycle": 3,
    "qzone_dry_run": False,
    "qzone_owner_qq": "",
    "qzone_friend_batch_size": 8,
    "qzone_feed_count": 30,
    "qzone_delay_min_sec": 15,
    "qzone_delay_max_sec": 30,
}
LEGACY_DEFAULTS = {
    "auto_accept_group_invite": False,
    "group_guard_auto_blacklist": True,
    "group_guard_reject_reentry": True,
    "group_guard_notify_admin": True,
    "sticker_trigger_enabled": False,
    "sticker_trigger_count": 5,
    "sticker_trigger_command": '/抽表情',
    "sticker_trigger_interval_sec": 60,
    "sticker_trigger_cooldown_sec": 30,
    "sticker_trigger_probability": 100,
    "sticker_trigger_groups": [],
    "sticker_trigger_cross_users": True,

    "image_summary_enabled": False,
    "image_summary_probability": 100,
    "image_summary_rules": ["[Airi 的图片]|1", "[Airi 的表情包]|1"],
    "self_mention_wakeup_enabled": True,
    "self_mention_group_whitelist": [],
    "self_mention_private_whitelist": [],
    "at_command_suppress_llm_enabled": True,
    "at_command_external_rules": [],
    "ignore_official_qq_bots_enabled": True,
    "keyword_wakeup_enabled": False,
    "keyword_wakeup_private_enabled": False,
    "keyword_wakeup_words": [],
    "keyword_wakeup_mode": "contains",
    "keyword_wakeup_group_whitelist": [],
    "keyword_wakeup_user_whitelist": [],
    "mention_tool_enabled": True,
    "mute_tool_enabled": False,
    "mute_duration_min": 1,
    "mute_duration_max": 10,
    "welcome_enabled": False,
    "welcome_message": "你好！我是 Airi，很高兴加入这个群聊！",
    "welcome_images": [],
    "auto_accept_friend_request": False,
    "friend_welcome_enabled": False,
    "request_approval_enabled": False,
    "request_approval_qq": "",
    "poke_stats_enabled": True,
    "poke_rank_max_limit": 100,
    "poke_background_source": 'gallery',
    "poke_background_light_opacity": 59,
    "poke_background_dark_opacity": 59,
    "poke_background_light_category": 'AI绘图亮',
    "poke_background_dark_category": 'AI绘图暗',
    "poke_background_day_start": '06:00',
    "poke_background_night_start": '18:00',
    "poke_background_fallback": True,
    "poke_background_avoid_repeat": True,
    "qzone_auto_like_enabled": False,
    "qzone_poll_interval_sec": 300,
    "qzone_max_likes_per_cycle": 3,
    "qzone_dry_run": True,
    "qzone_owner_qq": "",
    "qzone_friend_batch_size": 8,
    "qzone_feed_count": 30,
    "qzone_delay_min_sec": 15,
    "qzone_delay_max_sec": 30,
}
MIGRATION_KEY = "airi_group_settings_migrated"


def _section(config: dict, path: tuple[str, ...]) -> dict:
    current = config
    for part in path[:-1]:
        child = current.get(part)
        if not isinstance(child, dict):
            child = {}
            current[part] = child
        current = child
    return current


def option(config: dict, key: str, default: Any = None) -> Any:
    """Read grouped configuration, falling back to legacy top-level fields."""
    path = PATHS.get(key)
    if not path:
        return config.get(key, default)
    current: Any = config
    for part in path:
        if not isinstance(current, dict) or part not in current:
            return config.get(key, default)
        current = current[part]
    return current


def migrate(config: dict) -> bool:
    """Migrate old settings and remove the retired QQ profile-card auto-like setting.

    Existing grouped values different from their defaults are never replaced.
    An older, enabled Qzone installation's dry-run=true is preserved; in new
    installs the new default is false so the feature has a single master switch.
    """
    removed_profile_like = False
    for key in (
        "profile_like_auto_reply_enabled",
        "profile_like_reply_times",
        "profile_like_daily_limit",
        "profile_like_cooldown_sec",
    ):
        if key in config:
            config.pop(key, None)
            removed_profile_like = True
    if "profile_like_settings" in config:
        config.pop("profile_like_settings", None)
        removed_profile_like = True

    if config.get(MIGRATION_KEY):
        if removed_profile_like:
            save = getattr(config, "save_config", None)
            if callable(save):
                try:
                    save()
                except Exception:
                    pass
        return removed_profile_like

    for key, path in PATHS.items():
        target = _section(config, path)
        name = path[-1]
        target.setdefault(name, NEW_DEFAULTS[key])
        if key not in config:
            continue

        previous = config[key]
        changed_from_old_default = previous != LEGACY_DEFAULTS[key]
        if key == "qzone_dry_run" and config.get("qzone_auto_like_enabled", False):
            changed_from_old_default = True
        if changed_from_old_default and target[name] == NEW_DEFAULTS[key]:
            target[name] = previous

    config[MIGRATION_KEY] = True
    save = getattr(config, "save_config", None)
    if callable(save):
        try:
            save()
        except Exception:
            # Not every AstrBot/test configuration wrapper has a writable
            # backing file; runtime still uses the migrated in-memory values.
            pass
    return True
