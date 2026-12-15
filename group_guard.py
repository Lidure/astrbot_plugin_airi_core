"""OneBot pre-pipeline group protection using AstrBot's native blacklist only."""
from collections import OrderedDict
from collections.abc import Mapping
from functools import wraps

MARKER = "_airi_group_guard"


def qq(value):
    if type(value) not in (str, int):
        return ""
    value = str(value)
    return value if value.isascii() and value.isdecimal() and value[0] != "0" else ""


class GroupGuard:
    def __init__(self, manager, settings, logger, auto_accept_invites=lambda: False, pending_invite=None, resolved_invite=None, invite_history=None, known_invite=None):
        self.manager, self.settings, self.logger = manager, settings, logger
        self.auto_accept_invites = auto_accept_invites
        self.pending_invite = pending_invite
        self.resolved_invite = resolved_invite
        self.invite_history = invite_history
        self.known_invite = known_invite
        self._invite_results = OrderedDict()
        self._invite_inflight = set()
        self._join_seen = set()

    def enabled(self, key):
        return self.settings().get(key, True) is True

    def profiles(self):
        return tuple(self.manager.confs.values())

    @staticmethod
    def entries(profile):
        entries = profile.get("platform_settings", {}).get("id_blacklist")
        if not isinstance(entries, list):
            raise ValueError("AstrBot native blacklist is not a list")
        return entries

    def blocked(self, group, platform=""):
        if not qq(group):
            return False
        keys = {group}
        if platform:
            keys.add(f"{platform}:GroupMessage:{group}")
        for profile in self.profiles():
            for item in self.entries(profile):
                entry = str(item).strip()
                if entry in keys:
                    return True
                if not platform and entry.endswith(f":GroupMessage:{group}"):
                    return True
        return False

    @staticmethod
    def group_from_entry(entry):
        value = str(entry).strip()
        if qq(value):
            return value
        parts = value.split(":")
        if len(parts) == 3 and parts[0] and parts[1] == "GroupMessage":
            return qq(parts[2])
        return ""

    def blacklist_snapshot(self):
        groups = {}
        for profile_id, profile in self.manager.confs.items():
            for entry in self.entries(profile):
                group = self.group_from_entry(entry)
                if group:
                    groups.setdefault(group, set()).add(str(profile_id))
        return [{"group_id": group, "profile_count": len(profiles)}
                for group, profiles in sorted(groups.items(), key=lambda pair: (len(pair[0]), pair[0]))]

    def unblock(self, group):
        if not qq(group):
            raise ValueError("群号不正确")
        # Preserve unrelated entries and never overwrite another profile's list.
        profiles = [(profile, self.entries(profile)) for profile in self.profiles()]
        removed = 0
        for profile, entries in profiles:
            original = entries[:]
            filtered = [entry for entry in original if self.group_from_entry(entry) != group]
            if filtered == original:
                continue
            entries[:] = filtered
            try:
                profile.save_config()
            except Exception:
                entries[:] = original
                raise
            removed += len(original) - len(filtered)
        return removed

    def add(self, group):
        # No await between reading and saving: other event-loop tasks cannot
        # overwrite this read/modify/write. Use AstrBot's revision-aware writer.
        if not qq(group):
            raise ValueError("invalid group ID")
        profiles = [(p, self.entries(p)) for p in self.profiles()]
        changed = False
        for profile, entries in profiles:
            if group in {str(x).strip() for x in entries}:
                continue
            entries.append(group)
            try:
                profile.save_config()
            except Exception:
                entries.pop()
                raise
            changed = True
        return changed

    async def handle(self, adapter, raw):
        if not isinstance(raw, Mapping):
            return False
        group, bot, user = (qq(raw.get(k)) for k in ("group_id", "self_id", "user_id"))
        if not group or not bot:
            return False
        post, notice, subtype = (raw.get(k) for k in ("post_type", "notice_type", "sub_type"))
        platform = str(adapter.meta().id)
        kick = (post == "notice" and notice == "group_decrease" and subtype == "kick_me"
                and user == bot and qq(raw.get("operator_id")) not in ("", bot))
        if kick and self.enabled("auto_blacklist"):
            try:
                changed = self.add(group)
            except Exception:
                self.logger.exception("Airi 群保护：原生黑名单写入失败")
                return True
            if changed:
                self.logger.info(f"Airi 群保护：群 {group} 已加入 AstrBot 原生黑名单")
                if self.enabled("notify_admin"):
                    admins = self.manager.default_conf.get("admins_id", [])
                    if isinstance(admins, list):
                        for admin in sorted({qq(x) for x in admins} - {"", bot}):
                            try:
                                await adapter.bot.call_action("send_private_msg", self_id=int(bot),
                                    user_id=int(admin), message=f"🌸 Airi 群保护通知\n群号：{group}\nBot 被移出群聊，已加入 AstrBot 原生黑名单。")
                            except Exception:
                                self.logger.exception("Airi 群保护：管理员通知失败")
            return True
        invite = post == "request" and raw.get("request_type") == "group" and subtype == "invite"
        joined = post == "notice" and notice == "group_increase" and user == bot
        if not (invite or joined):
            return False
        if invite:
            # SnowLuma also emits invitations addressed to other group members.
            # Standard OneBot may omit invited_id; its invite subtype targets self.
            if "invited_id" in raw and qq(raw["invited_id"]) != bot:
                return True
            if not user or user == bot:
                return True
            if self.known_invite is not None and self.known_invite(raw):
                return True
        if joined:
            self._join_seen.update(key for key in self._invite_inflight if key[1:3] == (bot, group))
        if joined and self.resolved_invite is not None:
            try:
                self.resolved_invite(group, bot)
            except Exception:
                self.logger.exception("Airi 群邀请：清理已入群请求失败")
        blocked = self.blocked(group, platform)
        if invite and blocked and not self.enabled("reject_reentry"):
            # Never auto-approve a native-blacklisted group, even if active rejection is off.
            if self.pending_invite is not None:
                await self.pending_invite(adapter, raw, "blocked")
            return True
        if invite and not blocked and self.auto_accept_invites():
            return await self._process_invite(adapter, raw, group, bot, approve=True)
        if invite and not blocked and self.pending_invite is not None:
            await self.pending_invite(adapter, raw, "pending")
            return True
        if not blocked or not self.enabled("reject_reentry"):
            return False
        try:
            if invite:
                return await self._process_invite(adapter, raw, group, bot, approve=False)
            else:
                await adapter.bot.call_action("set_group_leave", self_id=int(bot),
                    group_id=int(group), is_dismiss=False)
            self.logger.info(f"Airi 群保护：已处理黑名单群 {group} 的入群事件")
        except Exception:
            self.logger.exception("Airi 群保护：拒绝邀请或退出群聊失败")
        # Do not let a blocked invite reach the ordinary approval path.
        return True

    async def _process_invite(self, adapter, raw, group, bot, *, approve):
        flag = raw.get("flag")
        if not isinstance(flag, str) or not flag.strip():
            self.logger.warning("Airi 群邀请：缺少有效的 OneBot 审批凭据，不自动操作")
            return True
        # SnowLuma's canonical flag embeds group and request type. Reject mismatches
        # rather than trusting a separately supplied group_id.
        if flag.startswith("slreq:"):
            parts = flag.split(":")
            if (len(parts) != 6 or parts[1] != "1" or not qq(parts[2])
                    or parts[3] != group or parts[4] not in ("2", "22")
                    or parts[5] not in ("0", "1")):
                self.logger.warning("Airi 群邀请：SnowLuma 审批凭据与事件不匹配")
                return True
        key = (str(adapter.meta().id), bot, group, flag)
        if self.known_invite is not None and self.known_invite(raw):
            return True
        if key in self._invite_results or key in self._invite_inflight:
            return True
        self._invite_inflight.add(key)
        try:
            params = dict(self_id=int(bot), flag=flag, sub_type="invite", approve=approve)
            if not approve:
                params["reason"] = "该群已在 AstrBot 黑名单中"
            await adapter.bot.call_action("set_group_add_request", **params)
            if self.invite_history is not None:
                try:
                    await self.invite_history(adapter,raw,"approved" if approve else "rejected")
                except Exception:
                    self.logger.exception("Airi 群邀请：保存处理历史失败")
            elif self.resolved_invite is not None:
                try:
                    self.resolved_invite(group, bot, flag)
                except Exception:
                    self.logger.exception("Airi 群邀请：清理已处理请求失败")
            self.logger.info(f"Airi 群邀请：群 {group} {'已提交同意' if approve else '已拒绝'}")
        except Exception:
            # The upstream may have acted before the response was lost; do not
            # automatically retry or fall through to a second approval handler.
            self.logger.exception(f"Airi 群邀请：群 {group} 审批接口失败，需人工核查")
            if self.pending_invite is not None:
                await self.pending_invite(adapter, raw, "uncertain")
            if self.invite_history is not None:
                try:
                    await self.invite_history(adapter,raw,"uncertain")
                except Exception:
                    self.logger.exception("Airi 群邀请：保存异常历史失败")
        finally:
            if key in self._join_seen and self.resolved_invite is not None:
                try:
                    self.resolved_invite(group,bot)
                except Exception:
                    self.logger.exception("Airi 群邀请：保存并发入群确认失败")
            self._join_seen.discard(key)
            self._invite_inflight.discard(key)
            self._invite_results[key] = None
            if len(self._invite_results) > 2048:
                self._invite_results.popitem(last=False)
        return True


class GroupGuardHook:
    """Install before AstrBot creates the pipeline snapshot; restore on unload."""
    def __init__(self, adapter_class, guard):
        self.cls, self.owner = adapter_class, object()
        current = adapter_class.convert_message
        state = getattr(current, MARKER, None)
        if state is None:
            state = {"original": current}

            @wraps(current)
            async def wrapper(adapter, raw):
                active = state.get("guard")
                if active is not None:
                    try:
                        if await active.handle(adapter, raw):
                            return None
                    except Exception:
                        active.logger.exception("Airi 群保护：事件检查失败")
                return await state["original"](adapter, raw)

            setattr(wrapper, MARKER, state)
            adapter_class.convert_message = wrapper
        self.state = state
        self.wrapper = adapter_class.convert_message
        state.update(owner=self.owner, guard=guard)

    def close(self):
        if self.state.get("owner") is self.owner:
            self.state.update(owner=None, guard=None)
            if self.cls.convert_message is self.wrapper:
                self.cls.convert_message = self.state["original"]
