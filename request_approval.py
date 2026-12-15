from __future__ import annotations

import json
import hashlib
import asyncio
import base64
import io
import os
import tempfile
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image

if __package__:
    from .avatar_cache import _download_bytes, qq_group_avatar_url
else:
    from avatar_cache import _download_bytes, qq_group_avatar_url


SNOWLUMA_FRIEND_REQUEST_PROMPT = "请求添加你为好友"


class PendingRequestStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data = self._load()

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"next_id": 1, "requests": {}, "history": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, TypeError):
            return {"next_id": 1, "requests": {}, "history": {}}
        if not isinstance(data, dict):
            return {"next_id": 1, "requests": {}, "history": {}}
        next_id = data.get("next_id", 1)
        requests = data.get("requests", {})
        try:
            next_id = max(1, int(next_id))
        except (TypeError, ValueError):
            next_id = 1
        if not isinstance(requests, dict):
            requests = {}
        history = data.get("history", {})
        return {"next_id": next_id, "requests": requests, "history": history if isinstance(history, dict) else {}}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self._data, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, self.path)
        finally:
            try:
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
            except OSError:
                pass

    def add(self, request: Mapping[str, Any]) -> dict[str, Any]:
        request_id = f"A{int(self._data['next_id']):03d}"
        self._data["next_id"] = int(self._data["next_id"]) + 1
        item = dict(request)
        item["request_id"] = request_id
        item.setdefault("created_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        self._data["requests"][request_id] = item
        self._save()
        return dict(item)

    def find_invite(self, request):
        for item in self._data["requests"].values():
            if (isinstance(item, dict) and item.get("kind") == "group_invite"
                    and str(item.get("flag")) == str(request.get("flag"))
                    and str(item.get("group_id")) == str(request.get("group_id"))
                    and str(item.get("self_id") or request.get("self_id") or "") == str(request.get("self_id") or item.get("self_id") or "")):
                return dict(item)
        return None

    def add_invite(self, request):
        existing = self.find_invite(request)
        if existing:
            return existing, False
        return self.add(request), True

    @staticmethod
    def invite_key(item):
        return hashlib.sha256(json.dumps([str(item.get(k) or "") for k in
            ("self_id","group_id","flag")],ensure_ascii=False).encode()).hexdigest()

    def known_invite(self, raw):
        return self.invite_key(raw) in self._data["history"]

    def history_item(self, request_id):
        return next((dict(x) for x in self._data["history"].values()
                     if isinstance(x,dict) and x.get("request_id")==request_id),None)

    def record_group_result(self, item, outcome, method, *, remove_pending=True, processed_at=None):
        if item.get("kind") != "group_invite":
            return None
        key = self.invite_key(item)
        previous = self._data["history"].copy()
        pending = self._data["requests"].copy()
        prior = previous.get(key, {})
        row = {k:v for k,v in item.items() if k != "flag"}
        # Keep the original request identity and historical metadata.
        row["request_id"] = prior.get("request_id") or item.get("request_id")
        # A join notice may arrive before the approval API responds.
        row["outcome"] = "joined" if prior.get("outcome")=="joined" and outcome in ("approved","uncertain") else outcome
        row["method"] = method
        if prior.get("joined_at"):
            row["joined_at"] = prior["joined_at"]
        row["processed_at"] = processed_at if processed_at is not None else datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if prior.get("group_profile") and not row.get("group_profile"):
            row["group_profile"] = prior["group_profile"]
        self._data["history"][key] = row
        if remove_pending:
            self._data["requests"].pop(item.get("request_id"),None)
        # Bound persistent storage; newest records stay available.
        if len(self._data["history"]) > 1000:
            oldest = min(self._data["history"],key=lambda k:self._data["history"][k].get("processed_at",""))
            self._data["history"].pop(oldest)
        try:
            self._save()
        except Exception:
            self._data["history"],self._data["requests"] = previous,pending
            raise
        return dict(row)

    def remove_group_invites(self, group, bot, flag=None):
        items = [dict(item) for item in self._data["requests"].values()
                 if isinstance(item,dict) and item.get("kind")=="group_invite"
                 and str(item.get("group_id"))==str(group)
                 and str(item.get("self_id") or "")==str(bot)
                 and (flag is None or item.get("flag")==flag)]
        for item in items:
            self.record_group_result(item,"joined","join_notice")
        # Upgrade a successful approval to confirmed membership without changing its method.
        if flag is None:
            changed = False
            for row in self._data["history"].values():
                if (str(row.get("group_id"))==str(group) and str(row.get("self_id"))==str(bot)
                    and row.get("outcome") in ("approved","uncertain")):
                    row["outcome"]="joined"
                    row["joined_at"]=datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    changed=True
            if changed:
                self._save()
        return len(items)

    def update_group_profile(self, request_id, profile):
        item = self._data["requests"].get(request_id)
        if not isinstance(item,dict):
            item = next((row for row in self._data["history"].values() if row.get("request_id")==request_id),None)
        if not isinstance(item, dict) or item.get("kind") != "group_invite":
            return False
        previous = dict(item)
        item["group_profile"] = dict(profile)
        try:
            self._save()
        except Exception:
            item.clear()
            item.update(previous)
            raise
        return True

    def get(self, request_id: str) -> dict[str, Any] | None:
        item = self._data.get("requests", {}).get(str(request_id).strip().upper())
        return dict(item) if isinstance(item, dict) else None

    def remove(self, request_id: str) -> dict[str, Any] | None:
        key = str(request_id).strip().upper()
        item = self._data.get("requests", {}).pop(key, None)
        if item is not None:
            self._save()
        return dict(item) if isinstance(item, dict) else None


class RequestApprovalManager:
    def __init__(self, path: str | Path):
        self.store = PendingRequestStore(path)
        self.group_blocked = lambda group: False

    @staticmethod
    def _parse_raw(raw: Any) -> dict[str, Any] | None:
        if not isinstance(raw, Mapping) or raw.get("post_type") != "request":
            return None

        flag = str(raw.get("flag") or "").strip()
        if not flag:
            return None

        request_type = raw.get("request_type")
        if request_type == "friend":
            return {
                "kind": "friend",
                "flag": flag,
                "user_id": str(raw.get("user_id") or ""),
                "comment": str(raw.get("comment") or "无"),
            }

        if request_type == "group" and raw.get("sub_type") == "invite":
            if "invited_id" in raw and str(raw.get("invited_id")) != str(raw.get("self_id")):
                return None
            return {
                "kind": "group_invite",
                "flag": flag,
                "user_id": str(raw.get("user_id") or ""),
                "group_id": str(raw.get("group_id") or ""),
                "comment": str(raw.get("comment") or "无"),
            }
        return None

    def queue_group_invite(self, raw, *, status="pending", source=None,
                           nickname="", group_name="", created_at=None):
        request = self._parse_raw(raw)
        if not request or request["kind"] != "group_invite":
            raise ValueError("无效的群邀请")
        group, bot, user = (str(raw.get(k) or "") for k in ("group_id", "self_id", "user_id"))
        if not all(v.isascii() and v.isdigit() and int(v) > 0 for v in (group, bot, user)) or bot == user:
            raise ValueError("无效的群邀请身份")
        flag = request["flag"]
        if flag.startswith("slreq:"):
            parts = flag.split(":")
            if (len(parts) != 6 or parts[1] != "1" or not parts[2].isascii()
                    or not parts[2].isdigit() or int(parts[2]) <= 0 or parts[3] != group
                    or parts[4] not in ("2", "22") or parts[5] not in ("0", "1")):
                raise ValueError("审批凭据与群邀请不匹配")
        request["self_id"] = bot
        request["source"] = source or ("snowluma_card" if flag.startswith("slreq:") and flag.split(":")[4] == "2" else "onebot_invite")
        request["status"] = status
        request["nickname"] = nickname or str(raw.get("nickname") or "")
        request["group_name"] = group_name or str(raw.get("group_name") or "")
        if created_at:
            request["created_at"] = created_at
        elif type(raw.get("time")) is int and raw["time"] > 0:
            try:
                request["created_at"] = datetime.fromtimestamp(raw["time"]).strftime("%Y-%m-%d %H:%M:%S")
            except (OSError, OverflowError, ValueError):
                pass
        return self.store.add_invite(request)

    @staticmethod
    def normalize_group_profile(group, info):
        if not isinstance(info, Mapping) or str(info.get("group_id", "")) != str(group):
            raise ValueError("群资料与邀请群号不匹配")
        def string(key, limit=3000):
            value = info.get(key)
            return value.strip()[:limit] if isinstance(value, str) else ""
        def positive(key):
            value = info.get(key)
            return value if type(value) is int and 0 < value <= 10**10 else None
        name = string("group_name", 200)
        description = string("group_description")
        memo = string("group_memo")
        count, capacity = positive("member_count"), positive("max_member_count")
        if not any((name, description, memo, count, capacity)):
            raise ValueError("QQ 未返回可用群资料")
        return {"name": name, "description": description, "memo": memo,
                "member_count": count, "max_member_count": capacity,
                "created_timestamp": positive("group_create_time"),
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}

    @staticmethod
    def group_avatar_data(group):
        group = str(group)
        if not group.isascii() or not group.isdigit() or len(group) > 20:
            return ""
        try:
            raw = _download_bytes(qq_group_avatar_url(group))
            with Image.open(io.BytesIO(raw)) as img:
                if img.width * img.height > 4000000:
                    return ""
                img.thumbnail((128,128))
                output = io.BytesIO()
                img.convert("RGB").save(output, format="JPEG", quality=85)
            return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii")
        except Exception:
            return ""

    async def refresh_group_profile(self, request_id, client):
        item = self.store.get(request_id) or self.store.history_item(request_id)
        if not item or item.get("kind") != "group_invite":
            raise ValueError("未找到群邀请")
        group, bot = str(item.get("group_id") or ""), str(item.get("self_id") or "")
        if not group.isascii() or not group.isdigit() or len(group) > 20:
            raise ValueError("群号无效")
        call = getattr(client, "call_action", None)
        if callable(call):
            params = {"group_id": int(group), "no_cache": False}
            if bot.isascii() and bot.isdigit():
                params["self_id"] = int(bot)
            coro = call("get_group_info", **params)
        else:
            coro = client.get_group_info(group_id=int(group), no_cache=False)
        result, avatar = await asyncio.gather(
            asyncio.wait_for(coro, timeout=8),
            asyncio.to_thread(self.group_avatar_data, group),
            return_exceptions=True)
        if isinstance(result, BaseException):
            raise RuntimeError("QQ 暂时无法返回群资料") from result
        profile = self.normalize_group_profile(group, result)
        previous = item.get("group_profile") or {}
        profile["avatar"] = avatar if isinstance(avatar, str) and avatar else previous.get("avatar", "")
        if not self.store.update_group_profile(request_id, profile):
            raise ValueError("该邀请已处理")
        return profile

    @staticmethod
    def public_group_profile(item):
        profile = item.get("group_profile")
        if not isinstance(profile, dict):
            return {}
        result = {key: profile.get(key) for key in ("name","description","memo","member_count","max_member_count","created_timestamp","updated_at")}
        avatar = profile.get("avatar")
        result["avatar"] = avatar if isinstance(avatar, str) and avatar.startswith("data:image/jpeg;base64,") and len(avatar) < 100000 else ""
        return result

    @staticmethod
    async def _review_group(client, item, approve):
        params = {"flag": str(item.get("flag") or ""), "sub_type": "invite", "approve": approve}
        bot = str(item.get("self_id") or "")
        if bot.isascii() and bot.isdigit() and int(bot) > 0:
            call = getattr(client, "call_action", None)
            if not callable(call):
                raise RuntimeError("无法定位邀请所属 Bot，请在对应账号中处理")
            return await call("set_group_add_request", self_id=int(bot), **params)
        return await client.set_group_add_request(**params)

    @staticmethod
    async def _safe_nickname(client: Any, user_id: str) -> str:
        try:
            info = await client.get_stranger_info(user_id=int(user_id))
            if isinstance(info, dict):
                return str(info.get("nickname") or info.get("nick") or "未知昵称")
        except Exception:
            pass
        return "未知昵称"

    @staticmethod
    async def _safe_group_name(client: Any, group_id: str) -> str:
        try:
            info = await client.get_group_info(group_id=int(group_id))
            if isinstance(info, dict):
                return str(info.get("group_name") or "未知群名")
        except Exception:
            pass
        return "未知群名"

    @staticmethod
    def _friend_message(item: Mapping[str, Any]) -> str:
        rid = item["request_id"]
        return (
            f"【好友申请】{rid}\n"
            f"昵称：{item.get('nickname') or '未知昵称'}\n"
            f"QQ：{item.get('user_id') or '未知'}\n"
            f"验证信息：{item.get('comment') or '无'}\n\n"
            f"回复 /同意申请 {rid} 或 /拒绝申请 {rid}"
        )

    @staticmethod
    def _group_message(item: Mapping[str, Any]) -> str:
        rid = item["request_id"]
        return (
            f"【群邀请】{rid}\n"
            f"邀请人：{item.get('nickname') or '未知昵称'} ({item.get('user_id') or '未知'})\n"
            f"群聊：{item.get('group_name') or '未知群名'} ({item.get('group_id') or '未知'})\n"
            f"验证信息：{item.get('comment') or '无'}\n\n"
            f"回复 /同意申请 {rid} 或 /拒绝申请 {rid}"
        )

    async def _handle_request_data(
        self,
        event: Any,
        request: dict[str, Any],
        *,
        auto_accept_friend: bool,
        approval_enabled: bool,
        approval_qq: str,
    ) -> str:
        client = getattr(event, "bot", None)
        if client is None:
            return "missing_client"

        if request["kind"] == "friend" and auto_accept_friend:
            try:
                await client.set_friend_add_request(
                    flag=request["flag"], approve=True
                )
            except Exception:
                return "auto_approve_failed"
            return "auto_approved_friend"

        approval_qq = str(approval_qq or "").strip()
        if not approval_enabled or not approval_qq.isdigit():
            return "ignored"

        request["nickname"] = await self._safe_nickname(client, request["user_id"])
        if request["kind"] == "group_invite":
            request["group_name"] = await self._safe_group_name(
                client, request["group_id"]
            )

        item = self.store.add(request)
        message = (
            self._friend_message(item)
            if item["kind"] == "friend"
            else self._group_message(item)
        )
        try:
            await client.send_private_msg(user_id=int(approval_qq), message=message)
        except Exception:
            self.store.remove(item["request_id"])
            return "notify_failed"
        return "queued_friend" if item["kind"] == "friend" else "queued_group_invite"

    async def handle_request(
        self,
        event: Any,
        *,
        auto_accept_friend: bool,
        approval_enabled: bool,
        approval_qq: str,
    ) -> str:
        raw = getattr(getattr(event, "message_obj", None), "raw_message", None)
        request = self._parse_raw(raw)
        if request:
            return await self._handle_request_data(
                event,
                request,
                auto_accept_friend=auto_accept_friend,
                approval_enabled=approval_enabled,
                approval_qq=approval_qq,
            )

        return await self.handle_snowluma_friend_prompt(
            event,
            auto_accept_friend=auto_accept_friend,
            approval_enabled=approval_enabled,
            approval_qq=approval_qq,
        )

    async def handle_snowluma_friend_prompt(
        self,
        event: Any,
        *,
        auto_accept_friend: bool,
        approval_enabled: bool,
        approval_qq: str,
    ) -> str:
        """Handle Snowluma's fallback friend-request private system message.

        Some Snowluma builds expose an inbound friend request as the exact
        private-message text ``请求添加你为好友`` instead of emitting a OneBot
        ``post_type=request`` event. Snowluma's ``set_friend_add_request``
        accepts the applicant UIN in ``flag``, so the sender QQ can be used as
        a compatibility fallback without modifying Snowluma or AstrBot.
        """
        if not auto_accept_friend and not approval_enabled:
            return "ignored"

        is_private_chat = getattr(event, "is_private_chat", None)
        if not callable(is_private_chat) or not is_private_chat():
            return "ignored"

        text = str(getattr(event, "message_str", "") or "").strip()
        if text != SNOWLUMA_FRIEND_REQUEST_PROMPT:
            return "ignored"

        get_sender_id = getattr(event, "get_sender_id", None)
        if not callable(get_sender_id):
            return "ignored"
        user_id = str(get_sender_id() or "").strip()
        if not user_id.isdigit():
            return "ignored"

        get_self_id = getattr(event, "get_self_id", None)
        if callable(get_self_id) and user_id == str(get_self_id() or "").strip():
            return "ignored"

        stop_event = getattr(event, "stop_event", None)
        if callable(stop_event):
            stop_event()

        request = {
            "kind": "friend",
            "flag": user_id,
            "user_id": user_id,
            "comment": "Snowluma 未提供验证信息",
        }
        return await self._handle_request_data(
            event,
            request,
            auto_accept_friend=auto_accept_friend,
            approval_enabled=approval_enabled,
            approval_qq=approval_qq,
        )

    async def review_from_web(self, request_id: str, *, approve: bool, client: Any) -> str:
        """Review a pending request from the authenticated AstrBot dashboard.

        The dashboard session is already authenticated by AstrBot; this method
        intentionally does not impersonate the QQ approver used by chat commands.
        """
        if type(approve) is not bool:
            return "审批失败：无效的审批动作。"
        request_id = str(request_id or "").strip().upper()
        if not request_id:
            return "请提供申请编号。"
        item = self.store.get(request_id)
        if not item:
            return f"未找到待审批申请 {request_id}，可能已处理或编号有误。"
        if client is None:
            return "审批失败：当前 OneBot 客户端不可用。"
        if approve and item.get("kind") == "group_invite" and self.group_blocked(str(item.get("group_id") or "")):
            return "审批失败：该群在 AstrBot 原生黑名单中，请先解除拉黑。"
        try:
            if item.get("kind") == "friend":
                await client.set_friend_add_request(
                    flag=str(item.get("flag") or ""), approve=approve
                )
                label = "好友申请"
            elif item.get("kind") == "group_invite":
                await self._review_group(client, item, approve)
                label = "群邀请"
            else:
                return f"审批失败：申请 {request_id} 类型无效。"
        except Exception as exc:
            if item.get("kind") == "group_invite":
                self.store.record_group_result(item,"uncertain","web",remove_pending=False)
            return f"审批失败：{exc}。申请 {request_id} 已保留，可稍后重试。"
        if item.get("kind") == "group_invite":
            self.store.record_group_result(item,"approved" if approve else "rejected","web")
        else:
            self.store.remove(request_id)
        action = "同意" if approve else "拒绝"
        return f"已{action}{label} {request_id}。"

    async def review(
        self,
        event: Any,
        request_id: str,
        *,
        approve: bool,
        approval_qq: str,
    ) -> str:
        sender_id = str(event.get_sender_id() if hasattr(event, "get_sender_id") else "")
        approval_qq = str(approval_qq or "").strip()
        if not approval_qq or sender_id != approval_qq:
            return "你没有审批权限。"

        request_id = str(request_id or "").strip().upper()
        if not request_id:
            return "请提供申请编号，例如：/同意申请 A001"

        item = self.store.get(request_id)
        if not item:
            return f"未找到待审批申请 {request_id}，可能已处理或编号有误。"

        client = getattr(event, "bot", None)
        if client is None:
            return "审批失败：当前 OneBot 客户端不可用。"

        if approve and item.get("kind") == "group_invite" and self.group_blocked(str(item.get("group_id") or "")):
            return "审批失败：该群在 AstrBot 原生黑名单中，请先解除拉黑。"
        try:
            if item.get("kind") == "friend":
                await client.set_friend_add_request(
                    flag=str(item.get("flag") or ""), approve=approve
                )
                label = "好友申请"
            elif item.get("kind") == "group_invite":
                await self._review_group(client, item, approve)
                label = "群邀请"
            else:
                return f"审批失败：申请 {request_id} 类型无效。"
        except Exception as exc:
            if item.get("kind") == "group_invite":
                self.store.record_group_result(item,"uncertain","chat",remove_pending=False)
            return f"审批失败：{exc}。申请 {request_id} 已保留，可稍后重试。"
        if item.get("kind") == "group_invite":
            self.store.record_group_result(item,"approved" if approve else "rejected","chat")
        else:
            self.store.remove(request_id)
        action = "同意" if approve else "拒绝"
        return f"已{action}{label} {request_id}。"
