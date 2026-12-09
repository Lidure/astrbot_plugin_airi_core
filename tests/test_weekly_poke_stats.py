import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from poke_stats import PokeStatsStore, stats_week_key, build_rank_footer_stats
from console_api import ConsolePokeRanks

class WeeklyTests(unittest.TestCase):
    def test_boundary(self):
        self.assertEqual(stats_week_key(datetime(2026,12,7,3,59)), "2026-11-30")
        self.assertEqual(stats_week_key(datetime(2026,12,7,4)), "2026-12-07")
    def test_migration_restart_and_rollover(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"stats.json"
            path.write_text(json.dumps({"version":2,"groups":{"1":{"users":{"2":{"count":100}},"total":100}},"daily":{"key":"2026-12-09","groups":{"1":{"users":{"2":{"count":5}},"total":5}}}}))
            store=PokeStatsStore(path)
            now=datetime(2026,12,9,10)
            self.assertEqual(store.weekly_global_summary(now=now)["total_pokes"],5)
            self.assertTrue(store.weekly_global_summary(now=now)["week_partial"])
            store.record("1","2",now=now)
            store.record("2","2",now=datetime(2026,12,10,5))
            store=PokeStatsStore(path)
            now=datetime(2026,12,13,10)
            self.assertEqual(store.weekly_global_summary("2",now=now)["target_user_count"],7)
            self.assertEqual(store.weekly_group_summary("1",now=now)["group_total_rank"],1)
            self.assertEqual(store.weekly_group_leaderboard(now=now)["entries"],[("1",6),("2",1)])
            self.assertEqual(store.global_summary()["total_pokes"],102)
            self.assertEqual(store.daily_global_summary(now=now)["total_pokes"],0)
            self.assertEqual(store.weekly_global_summary(now=datetime(2026,12,14,4))["total_pokes"],0)
            store.record("1","2",now=datetime(2026,12,14,4))
            result=store.weekly_global_summary(now=datetime(2026,12,14,4))
            self.assertEqual(result["total_pokes"],1)
            self.assertFalse(result["week_partial"])
            self.assertEqual(build_rank_footer_stats(result,10)[0],("本周被戳","1 次"))
    def test_console_and_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=PokeStatsStore(Path(tmp)/"stats.json")
            store.record("1","2")
            ranks=ConsolePokeRanks().snapshot(store)
            self.assertEqual(ranks["weekly_users"][0]["count"],1)
            self.assertEqual(ranks["weekly_groups"][0]["id"],"1")
        source=(Path(__file__).resolve().parents[1]/"main.py").read_text()
        for name in ("poke周排行","poke周总排行","poke周群排行"):
            self.assertIn('@filter.command("'+name+'",',source)
