"""Consecutive OneBot animated-sticker detection and restricted command dispatch."""
from __future__ import annotations

from collections import OrderedDict, deque
from contextlib import aclosing
from copy import copy
from dataclasses import dataclass, field
import random
import time
from typing import Any

if __package__:
    from .config_sections import option
else:
    from config_sections import option

DEFAULTS = {
    "sticker_trigger_enabled": False,
    "sticker_trigger_count": 5,
    "sticker_trigger_command": "/抽表情",
    "sticker_trigger_interval_sec": 60,
    "sticker_trigger_cooldown_sec": 30,
    "sticker_trigger_probability": 100,
    "sticker_trigger_groups": [],
    "sticker_trigger_cross_users": True,
}

RANGES = {
    "sticker_trigger_count": (1, 50),
    "sticker_trigger_interval_sec": (1, 3600),
    "sticker_trigger_cooldown_sec": (0, 3600),
    "sticker_trigger_probability": (0, 100),
}


def validate_command(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("触发命令必须是文本，例如 /抽表情")
    command = value.strip()
    if not command.startswith("/") or not command[1:].strip() or len(command) > 200:
        raise ValueError("触发命令须以 / 开头，最多 200 字，例如 /抽表情")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError("触发命令只能是单行文本")
    return command


def _settings(config):
    enabled = option(config, "sticker_trigger_enabled", False) is True
    if not enabled:
        return None
    try:
        values = tuple(option(config, key, DEFAULTS[key]) for key in RANGES)
        if any(type(v) is not int or not low <= v <= high
               for v, (low, high) in zip(values, RANGES.values())):
            return None
        command = validate_command(option(config, "sticker_trigger_command", "/抽表情"))
        groups = option(config, "sticker_trigger_groups", [])
        if not isinstance(groups, list) or any(not str(v).isascii() or not str(v).isdigit() for v in groups):
            return None
        cross = option(config, "sticker_trigger_cross_users", True)
        if type(cross) is not bool:
            return None
        return (*values, command, tuple(sorted(set(map(str, groups)))), cross)
    except ValueError:
        return None


def count_stickers(raw: dict) -> int:
    """Count only pure animated-sticker image segments; whitespace is harmless.

    Never infer a sticker from the summary text, a filename, or GIF extension.
    A message with other content breaks the streak instead.
    """
    message = raw.get("message")
    if not isinstance(message, list):
        return 0
    count = 0
    for segment in message:
        if not isinstance(segment, dict) or not isinstance(segment.get("data"), dict):
            return 0
        kind, data = segment.get("type"), segment["data"]
        if kind == "text" and isinstance(data.get("text"), str) and not data["text"].strip():
            continue
        subtype = data.get("sub_type", data.get("subType"))
        if kind != "image" or type(subtype) not in (int, str) or str(subtype) != "1":
            return 0
        count += 1
    return count


@dataclass
class _Group:
    count: int = 0
    sender: str = ""
    last: float = 0.0
    cooldown_until: float = 0.0
    seen: deque = field(default_factory=lambda: deque(maxlen=128))


class StickerStreaks:
    """Bounded, ephemeral streaks; no awaits between read/update/threshold."""

    def __init__(self, clock=time.monotonic, rng=random, max_groups=2048):
        self.clock, self.rng, self.max_groups = clock, rng, max_groups
        self.groups: OrderedDict = OrderedDict()
        self.settings = None

    def observe(self, raw: Any, config: dict, platform_id: str = "") -> str | None:
        settings = _settings(config)
        if settings != self.settings:
            self.groups.clear()
            self.settings = settings
        if settings is None or not isinstance(raw, dict):
            return None
        # Only actual received group messages, not notices, outgoing messages,
        # synthetic command events, or private messages.
        if raw.get("post_type") != "message" or raw.get("message_type") != "group":
            return None
        self_id, group_id, sender = (str(raw.get(k) or "") for k in ("self_id", "group_id", "user_id"))
        if not group_id or not sender or not self_id or sender == self_id:
            return None
        limit, interval, cooldown, probability, command, allowed, cross_users = settings
        if allowed and group_id not in allowed:
            return None
        now = self.clock()
        key = (str(platform_id), self_id, group_id)
        state = self.groups.pop(key, _Group())
        self.groups[key] = state
        while len(self.groups) > self.max_groups:
            self.groups.popitem(last=False)
        message_id = str(raw.get("message_id") or "")
        if message_id and message_id in state.seen:
            return None
        if message_id:
            state.seen.append(message_id)
        count = count_stickers(raw)
        if (not count or now - state.last > interval
                or (not cross_users and state.sender != sender)):
            state.count = 0
        state.sender, state.last = sender, now
        if not count or now < state.cooldown_until:
            state.count = 0
            return None
        state.count += count
        if state.count < limit:
            return None
        # One attempt per threshold; no carry-over, no queued delayed commands.
        state.count = 0
        if probability < 100 and (probability == 0 or self.rng.randrange(100) >= probability):
            return None
        state.cooldown_until = now + cooldown
        return command


def _command_event(source, command):
    """Isolated event with actual group/sender routing and member permissions."""
    from astrbot.api.message_components import Plain
    from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import AiocqhttpMessageEvent
    from aiocqhttp import Event

    message = copy(source.message_obj)
    message.message = [Plain(text=command)]
    message.message_str = command
    raw = dict(source.message_obj.raw_message)
    raw["message"] = [{"type": "text", "data": {"text": command}}]
    raw["raw_message"] = command
    message.raw_message = Event(raw)
    event = AiocqhttpMessageEvent(command[1:].strip(), message, source.platform_meta,
                                  source.get_session_id(), source.bot)
    event.role = "member"
    event.is_wake = True
    event.is_at_or_wake_command = True
    event.should_call_llm(True)
    event.plugins_name = getattr(source, "plugins_name", None)
    event.set_extra("_airi_sticker_trigger", True)
    event.set_extra("_consumed_wake_prefix", "/")
    return event


async def dispatch_command(source, context, command: str, warn) -> bool:
    """Run exactly one registered member command under normal handler filters.

    The source event already passed AstrBot's whitelist, session, and rate
    checks. Do not re-inject counterfeit chat messages, invoke regex/listeners,
    invoke reserved commands, or bypass command permission filters. Commands
    that require a full LLM pipeline are not supported by this automation.
    """
    from astrbot.core.pipeline.context_utils import call_handler
    from astrbot.core.star.filter.command import CommandFilter
    from astrbot.core.star.filter.command_group import CommandGroupFilter
    from astrbot.core.star.filter.permission import PermissionType, PermissionTypeFilter
    from astrbot.core.star.star import star_map
    from astrbot.core.star.star_handler import EventType, star_handlers_registry
    from astrbot.core.utils.plugin_scope import plugin_scope

    command = validate_command(command)
    name = " ".join(command[1:].split())
    cfg = context.get_config(umo=source.unified_msg_origin)
    disabled = set(cfg.get("disabled_plugins", []))
    candidates = []
    for handler in star_handlers_registry.get_handlers_by_event_type(
        EventType.AdapterMessageEvent, plugins_name=getattr(source, "plugins_name", None)
    ):
        md = star_map.get(handler.handler_module_path)
        if md is None or not md.activated or md.reserved or md.name in disabled:
            continue
        filters = handler.event_filters
        if any(isinstance(f, CommandGroupFilter) for f in filters):
            continue
        names = [n for f in filters if isinstance(f, CommandFilter)
                 for n in f.get_complete_command_names()
                 if name == n or name.startswith(n + " ")]
        if names:
            candidates.append((max(map(len, names)), handler, md))
    if not candidates:
        warn(f"连续表情：找不到已启用的注册命令 {command}，已跳过")
        return False

    longest = max(length for length, _, _ in candidates)
    matches = []
    for length, handler, md in candidates:
        if length != longest:
            continue
        event = _command_event(source, command)
        # Privileged filters are never permitted, even when the actual fifth
        # sender happens to be an administrator.
        if any(isinstance(f, PermissionTypeFilter) and
               f.permission_type != PermissionType.MEMBER for f in handler.event_filters):
            continue
        try:
            if all(f.filter(event, cfg) for f in handler.event_filters):
                matches.append((handler, md, event, event.get_extra("parsed_params", {})))
        except Exception as exc:
            warn(f"连续表情：命令过滤失败，已跳过 ({type(exc).__name__})")
    if len(matches) != 1:
        warn(f"连续表情：命令 {command} 无唯一可用的普通成员处理器，已跳过")
        return False
    handler, md, event, params = matches[0]
    try:
        with plugin_scope(md.plugin_id):
            async with aclosing(call_handler(event, handler.handler, **params)) as results:
                async for _ in results:
                    result = event.get_result()
                    if result is not None and result.chain:
                        await event.send(result)
                    event.clear_result()
                    if event.is_stopped():
                        break
        return True
    finally:
        # No temporary files or synthetic LLM history are retained.
        event.cleanup_temporary_local_files()
