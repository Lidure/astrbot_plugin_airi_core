"""Globally customize OneBot image summaries at the outbound CQHttp boundary."""
from __future__ import annotations

from functools import wraps
import random
import re
from typing import Any, Callable

if __package__:
    from .config_sections import option
else:
    from config_sections import option

DEFAULT_RULES = ("[Airi 的图片]|1", "[Airi 的表情包]|1")
_SEND_ACTIONS = frozenset({
    "send_msg", "send_group_msg", "send_private_msg",
    "send_forward_msg", "send_group_forward_msg", "send_private_forward_msg",
})
_CQ_IMAGE = re.compile(r"\[CQ:image(?:,[^\[\]]*)?\]")
_MARKER = "_airi_image_summary_hook_v1"


def parse_rule(value: Any) -> tuple[str, int]:
    """Plain text means weight 1; a trailing |integer sets an explicit weight."""
    if not isinstance(value, str):
        raise ValueError("外显规则必须为文本")
    text, sep, raw = value.strip().rpartition("|")
    if not sep:
        text, raw = value.strip(), "1"
    text, raw = text.strip(), raw.strip()
    if not text or len(text) > 100 or "\n" in text or "\r" in text:
        raise ValueError("外显文字须为 1–100 个字符的单行文字")
    if not re.fullmatch(r"[0-9]{1,6}", raw) or not 0 <= int(raw) <= 100000:
        raise ValueError("外显权重须为 0–100000 的整数")
    return text, int(raw)


def normalize_rules(value: Any) -> list[str]:
    """Strict validation for the control-center API; retain order and duplicates."""
    if not isinstance(value, list) or len(value) > 100:
        raise ValueError("最多可配置 100 条图片外显")
    for entry in value:
        parse_rule(entry)
    return [entry.strip() for entry in value]


def make_selector(config: dict, rng=random) -> Callable[[], str | None] | None:
    if option(config, "image_summary_enabled", False) is not True:
        return None
    chance = option(config, "image_summary_probability", 100)
    if type(chance) is not int or not 0 < chance <= 100:
        return None
    entries = option(config, "image_summary_rules", list(DEFAULT_RULES))
    if not isinstance(entries, list):
        return None
    rules = []
    for entry in entries[:100]:
        try:
            text, weight = parse_rule(entry)
        except ValueError:
            continue
        if weight:
            rules.append((text, weight))
    if not rules:
        return None
    texts, weights = zip(*rules)

    def choose():
        if chance < 100 and rng.randrange(100) >= chance:
            return None
        return rng.choices(texts, weights=weights, k=1)[0]

    return choose


def _escape_cq(text: str) -> str:
    return text.replace("&", "&amp;").replace("[", "&#91;").replace("]", "&#93;").replace(",", "&#44;")


def _native_sticker(data: dict) -> bool:
    # Market stickers use their own emoji identity; don't change that metadata.
    return any(data.get(key) for key in ("emoji_id", "emojiId", "emoji_package_id", "emojiPackageId"))


def _rewrite_cq(message: str, choose: Callable, auto_escape: bool) -> str:
    if auto_escape:
        return message

    def replace(match):
        original = match.group()
        fields = original[len("[CQ:image,"):-1].split(",") if original.startswith("[CQ:image,") else []
        data = dict(field.split("=", 1) for field in fields if "=" in field)
        if not data.get("file") or _native_sticker(data):
            return original
        summary = choose()
        if summary is None:
            return original
        fields = [field for field in fields if not field.startswith("summary=")]
        return "[CQ:image," + ",".join(fields + ["summary=" + _escape_cq(summary)]) + "]"

    return _CQ_IMAGE.sub(replace, message)


def rewrite_message(message: Any, choose: Callable, *, auto_escape=False) -> Any:
    """Copy only changed branches; avoid touching non-image segments and node IDs."""
    if isinstance(message, str):
        return _rewrite_cq(message, choose, auto_escape)
    if isinstance(message, (list, tuple)):
        result = [rewrite_message(item, choose, auto_escape=auto_escape) for item in message]
        if all(new is old for new, old in zip(result, message)):
            return message
        return tuple(result) if isinstance(message, tuple) else result
    if not isinstance(message, dict):
        return message
    data = message.get("data")
    if not isinstance(data, dict):
        return message
    if message.get("type") == "image" and not _native_sticker(data):
        if not (data.get("file") or data.get("url")):
            return message
        summary = choose()
        if summary is not None:
            return {**message, "data": {**data, "summary": summary}}
    elif message.get("type") == "node":
        for key in ("content", "message"):
            if key in data:
                updated = rewrite_message(data[key], choose, auto_escape=auto_escape)
                if updated is not data[key]:
                    return {**message, "data": {**data, key: updated}}
    return message


def rewrite_params(action: str, params: dict, config: dict, rng=random) -> dict:
    if action not in _SEND_ACTIONS:
        return params
    choose = make_selector(config, rng)
    if choose is None:
        return params
    result = params
    auto_escape = params.get("auto_escape") in (True, "true", "1")
    for key in ("message", "messages", "nodes"):
        if key not in params:
            continue
        updated = rewrite_message(params[key], choose, auto_escape=auto_escape)
        if updated is not params[key]:
            if result is params:
                result = dict(params)
            result[key] = updated
    return result


class ImageSummaryHook:
    """One process-wide hook, safely replaced on Core reload and restored on unload."""

    def __init__(self, bot_class, get_config: Callable, warn: Callable):
        self.bot_class = bot_class
        self.owner = object()
        current = bot_class.call_action
        state = getattr(current, _MARKER, None)
        if isinstance(state, dict):
            self.wrapper = current
        else:
            original = current
            state = {"original": original}

            @wraps(original)
            async def wrapper(bot, action, **params):
                getter = state.get("getter")
                if getter is not None and action in _SEND_ACTIONS:
                    try:
                        params = rewrite_params(action, params, getter())
                    except Exception as exc:
                        state["warn"](f"图片外显处理失败，继续发送原消息：{exc}")
                return await original(bot, action, **params)

            setattr(wrapper, _MARKER, state)
            bot_class.call_action = wrapper
            self.wrapper = wrapper
        self.state = state
        state.update(owner=self.owner, getter=get_config, warn=warn)

    def close(self):
        if self.state.get("owner") is not self.owner:
            return
        self.state.update(getter=None, owner=None)
        if self.bot_class.call_action is self.wrapper:
            self.bot_class.call_action = self.state["original"]
