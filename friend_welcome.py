"""Durable at-most-once welcome claims for confirmed OneBot friendships."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any


def parse_friend_add_notice(raw: Any) -> tuple[str, str] | None:
    """Return (bot QQ, friend QQ) only for a genuine private add notice."""
    if (not isinstance(raw, dict) or raw.get("post_type") != "notice"
            or raw.get("notice_type") != "friend_add" or raw.get("group_id")):
        return None
    bot, user = str(raw.get("self_id", "")), str(raw.get("user_id", ""))
    if not all(x.isascii() and x.isdecimal() and 1 <= len(x) <= 20 and int(x) > 0
               and x == str(int(x)) for x in (bot, user)) or bot == user:
        return None
    return bot, user


class FriendWelcomeStore:
    """One committed claim per (bot, friend), even across reloads/processes.

    Commit *before* dispatch: an uncertain or interrupted network send is never
    replayed automatically. If the database is unavailable, callers fail closed.
    A connection per claim is safe in worker threads and needs no cleanup hook.
    """

    def __init__(self, path: Path):
        self.path = Path(path)

    def claim(self, bot_id: str, user_id: str) -> bool:
        with closing(sqlite3.connect(self.path, timeout=5)) as conn:
            with conn:
                conn.execute("""CREATE TABLE IF NOT EXISTS welcomed (
                    bot_id TEXT NOT NULL, user_id TEXT NOT NULL,
                    PRIMARY KEY (bot_id, user_id)
                )""")
                inserted = conn.execute(
                    "INSERT INTO welcomed (bot_id, user_id) VALUES (?, ?) "
                    "ON CONFLICT (bot_id, user_id) DO NOTHING",
                    (bot_id, user_id),
                ).rowcount == 1
            return inserted
