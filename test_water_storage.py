import os, sys, unittest
from datetime import date, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from habits import logic as L, plans as P
from habits.storage import Storage

TODAY = date(2026, 11, 26)


class TestWaterStorage(unittest.TestCase):
    def setUp(self):
        self.s = Storage(); self.gid = self.s.add_goal("Вода", 1800, "мл", TODAY)
    def total(self, d=TODAY): return self.s.totals_for_goal(self.gid).get(d, 0.0)
    def test_add_and_sum(self):
        self.s.add_water(self.gid, 250, TODAY, TODAY); self.s.add_water(self.gid, "500", TODAY, TODAY)
        self.assertEqual(self.total(), 750)
    def test_invalid_amounts_not_saved(self):
        for bad in (0, -5, "abc", None, 3001, float("nan")):
            with self.assertRaises(L.ValidationError, msg=repr(bad)): self.s.add_water(self.gid, bad, TODAY, TODAY)
        self.assertEqual(self.total(), 0)
    def test_daily_safety_cap(self):
        for _ in range(4): self.s.add_water(self.gid, 1500, TODAY, TODAY)       # ровно 6000
        with self.assertRaises(L.ValidationError): self.s.add_water(self.gid, 1, TODAY, TODAY)
        self.assertEqual(self.total(), 6000)
    def test_cap_is_per_day(self):
        self.s.add_water(self.gid, 3000, TODAY, TODAY); self.s.add_water(self.gid, 3000, TODAY, TODAY)
        self.s.add_water(self.gid, 3000, TODAY - timedelta(days=1), TODAY)       # вчера — отдельный счёт
        self.assertEqual(self.total(TODAY - timedelta(days=1)), 3000)
    def test_missing_goal_and_bad_day(self):
        with self.assertRaises(L.ValidationError): self.s.add_water(999, 250, TODAY, TODAY)
        with self.assertRaises(L.ValidationError): self.s.add_water(self.gid, 250, TODAY + timedelta(days=1), TODAY)
    def test_undo_removes_only_last_water_entry(self):
        self.s.add_log(self.gid, 100, TODAY, TODAY)                                # ручная запись без пометки
        self.s.add_water(self.gid, 250, TODAY, TODAY); self.s.add_water(self.gid, 500, TODAY, TODAY)
        self.assertTrue(self.s.undo_last_water(self.gid, TODAY)); self.assertEqual(self.total(), 350)
        self.assertTrue(self.s.undo_last_water(self.gid, TODAY)); self.assertEqual(self.total(), 100)
        self.assertFalse(self.s.undo_last_water(self.gid, TODAY)); self.assertEqual(self.total(), 100)
    def test_undo_other_day_untouched(self):
        y = TODAY - timedelta(days=1); self.s.add_water(self.gid, 250, y, TODAY)
        self.assertFalse(self.s.undo_last_water(self.gid, TODAY)); self.assertEqual(self.total(y), 250)
    def test_goal_met_and_streak_with_water(self):
        for d in range(3):
            for _ in range(2): self.s.add_water(self.gid, 900, TODAY - timedelta(days=d), TODAY)
        self.assertEqual(L.current_streak(self.s.totals_for_goal(self.gid), 1800, TODAY), 3)
    def test_set_goal_target(self):
        self.s.set_goal_target(self.gid, "2000"); self.assertEqual(self.s.get_goal(self.gid).daily_target, 2000)
        for bad in (0, -1, "x", None):
            with self.assertRaises(L.ValidationError): self.s.set_goal_target(self.gid, bad)
        with self.assertRaises(L.ValidationError): self.s.set_goal_target(999, 100)
        self.assertEqual(self.s.get_goal(self.gid).daily_target, 2000)
    def test_water_entries_survive_backup_roundtrip(self):
        import tempfile
        from habits import backup as B
        self.s.add_water(self.gid, 250, TODAY, TODAY)
        with tempfile.TemporaryDirectory() as d:
            path = B.write_backup_file(self.s, d); self.s.undo_last_water(self.gid, TODAY)
            B.restore_backup(self.s, path, d)
        self.assertEqual(self.total(), 250); self.assertTrue(self.s.undo_last_water(self.gid, TODAY))
    def test_plan_applies_water_goal_for_age(self):
        s2 = Storage(); s2.apply_plan(P.plans_for_age(12)[1].items, TODAY)
        g = L.find_water_goal(s2.list_goals()); self.assertEqual((g.daily_target, g.unit), (1600.0, "мл"))


if __name__ == "__main__":
    unittest.main()
