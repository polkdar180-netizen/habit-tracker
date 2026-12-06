import json, os, sys, tempfile, unittest
from datetime import date, datetime, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from habits import backup as B, logic as L, meds as M, pedometer as PD
from habits.storage import Storage

NOW = datetime(2026, 11, 26, 9, 0)      # четверг


class TestTimes(unittest.TestCase):
    def test_parse_time(self):
        self.assertEqual(M.parse_time("8:05"), "08:05"); self.assertEqual(M.parse_time(" 23:59 "), "23:59")
        self.assertEqual(M.parse_time("00:00"), "00:00"); self.assertEqual(M.parse_time("8.30"), "08:30")
    def test_bad_times(self):
        for bad in ("24:00", "7:60", "8:5", "abc", "", "12", "-1:00", "08:00:00", None, 800, "8:3O"):
            with self.assertRaises(L.ValidationError, msg=repr(bad)): M.parse_time(bad)
    def test_parse_times_sorted_unique(self):
        self.assertEqual(M.parse_times("20:30, 8:00; 14:00  08:00"), ("08:00", "14:00", "20:30"))
    def test_parse_times_errors(self):
        for bad in ("", "  ", None, ",,", "08:00, 99:00"):
            with self.assertRaises(L.ValidationError, msg=repr(bad)): M.parse_times(bad)
        with self.assertRaises(L.ValidationError): M.parse_times(", ".join(f"{h:02d}:00" for h in range(9)))
        M.parse_times(", ".join(f"{h:02d}:00" for h in range(8)))        # ровно 8 — можно


class TestValidation(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(M.validate_medication("  Витамин   D ", " 1  капсула ", ["09:00", "9:00"]),
                         ("Витамин D", "1 капсула", ("09:00",), M.ALL_DAYS))
    def test_name_dose_limits(self):
        for bad in ("", "  ", None, 5, "я" * 61):
            with self.assertRaises(L.ValidationError): M.validate_medication(bad, "", "08:00")
        with self.assertRaises(L.ValidationError): M.validate_medication("A", "я" * 41, "08:00")
        M.validate_medication("я" * 60, "", "08:00"); M.validate_medication("A", None, "08:00")
    def test_days(self):
        self.assertEqual(M.days_mask_from_list([0, 2, 4]), 0b10101)
        for bad in ([], None, [7], [-1], ["a"], [True], "123"):
            with self.assertRaises(L.ValidationError, msg=repr(bad)): M.days_mask_from_list(bad)
        for bad in (0, 128, -1, True, "1", None):
            with self.assertRaises(L.ValidationError, msg=repr(bad)): M.validate_days_mask(bad)
    def test_label(self):
        self.assertEqual(M.days_label(M.ALL_DAYS), "каждый день"); self.assertEqual(M.days_label(0b0010101), "Пн, Ср, Пт")


class TestSchedule(unittest.TestCase):
    def med(self, mid=1, times=("08:00", "21:00"), mask=M.ALL_DAYS, active=True):
        return M.Medication(mid, "Тест", "1 таб", times, mask, active)
    def test_today_only_future_times(self):
        occ = M.next_occurrences(("08:00", "21:00"), M.ALL_DAYS, NOW, 0)
        self.assertEqual(occ, [datetime(2026, 11, 26, 21, 0)])
    def test_exact_now_is_excluded(self):
        self.assertEqual(M.next_occurrences(("09:00",), M.ALL_DAYS, NOW, 0), [])
        self.assertEqual(M.next_occurrences(("09:01",), M.ALL_DAYS, NOW, 0), [datetime(2026, 11, 26, 9, 1)])
    def test_weekday_filter(self):
        occ = M.next_occurrences(("10:00",), 0b0000001, NOW, 14)                # только понедельники
        self.assertEqual([o.weekday() for o in occ], [0, 0]); self.assertEqual(occ[0], datetime(2026, 11, 30, 10, 0))
    def test_midnight_and_month_year_boundary(self):
        late = datetime(2026, 12, 31, 23, 59)
        occ = M.next_occurrences(("00:00", "23:59"), M.ALL_DAYS, late, 1)
        self.assertEqual(occ[0], datetime(2027, 1, 1, 0, 0)); self.assertEqual(occ[1], datetime(2027, 1, 1, 23, 59))
    def test_leap_day(self):
        occ = M.next_occurrences(("12:00",), M.ALL_DAYS, datetime(2028, 2, 28, 13, 0), 2)
        self.assertIn(datetime(2028, 2, 29, 12, 0), occ)
    def test_build_schedule_sorted_and_unique_ids(self):
        sch = M.build_schedule([self.med(1), self.med(2, ("07:30",))], NOW, 3)
        self.assertEqual([r.when for r in sch], sorted(r.when for r in sch))
        self.assertEqual(len({r.notif_id for r in sch}), len(sch))
    def test_inactive_skipped_and_empty(self):
        self.assertEqual(M.build_schedule([self.med(active=False)], NOW), [])
        self.assertEqual(M.build_schedule([], NOW), [])
    def test_limit_keeps_nearest(self):
        meds = [self.med(i, tuple(f"{h:02d}:00" for h in range(8))) for i in range(1, 6)]    # 5*8*15 > лимита
        sch = M.build_schedule(meds, NOW, 14)
        self.assertEqual(len(sch), M.MAX_SCHEDULED)
        self.assertEqual(sch[0].when, min(r.when for r in sch))
    def test_notification_text_privacy(self):
        self.assertEqual(M.reminder_text("Аспирин", "100 мг"), ("Пора принять лекарство", "Аспирин 100 мг"))
        t = M.reminder_text("Аспирин", "100 мг", hide_name=True)
        self.assertNotIn("Аспирин", t[0] + t[1])
        self.assertEqual(M.reminder_text("A", "")[1], "A")
    def test_schedule_end(self):
        sch = M.build_schedule([self.med()], NOW, 3)
        self.assertIsNone(M.schedule_end([], 3, NOW)); self.assertLessEqual(M.schedule_end(sch, 3, NOW), NOW + timedelta(days=3))


class TestMedStorage(unittest.TestCase):
    def setUp(self): self.s = Storage()
    def test_crud(self):
        mid = self.s.add_medication("Аспирин", "100 мг", "8:00, 21:00", 0b0011111)
        m = self.s.list_medications()[0]
        self.assertEqual((m.name, m.times, m.days_mask, m.active), ("Аспирин", ("08:00", "21:00"), 31, True))
        self.s.update_medication(mid, "Аспирин кардио", "50 мг", ["07:00"], M.ALL_DAYS)
        m = self.s.list_medications()[0]; self.assertEqual((m.name, m.times, m.days_mask), ("Аспирин кардио", ("07:00",), 127))
        self.s.set_medication_active(mid, False); self.assertFalse(self.s.list_medications()[0].active)
        self.s.delete_medication(mid); self.assertEqual(self.s.list_medications(), [])
    def test_invalid_not_saved(self):
        for args in (("", "", "08:00"), ("A", "", "25:00"), ("A", "", ""), ("A", "", "08:00", 0)):
            with self.assertRaises(L.ValidationError): self.s.add_medication(*args)
        self.assertEqual(self.s.list_medications(), [])
    def test_update_missing_and_invalid_keeps_old(self):
        with self.assertRaises(L.ValidationError): self.s.update_medication(99, "A", "", "08:00")
        mid = self.s.add_medication("A", "", "08:00")
        with self.assertRaises(L.ValidationError): self.s.update_medication(mid, "A", "", "bad")
        self.assertEqual(self.s.list_medications()[0].times, ("08:00",))
    def test_same_name_allowed_two_schedules(self):
        self.s.add_medication("Витамин D", "", "08:00"); self.s.add_medication("Витамин D", "", "20:00")
        self.assertEqual(len(self.s.list_medications()), 2)


class TestLedgerLogic(unittest.TestCase):
    def S(self, h, c, day=26, mi=0): return PD.Sample(datetime(2026, 11, day, h, mi), c)
    def test_baseline_only(self):
        u = PD.apply_sample(None, self.S(8, 5000)); self.assertEqual((u.accepted, u.increments, u.reason), (True, {}, "baseline"))
    def test_same_day_delta(self):
        self.assertEqual(PD.apply_sample(self.S(8, 1000), self.S(12, 3500)).increments, {date(2026, 11, 26): 2500})
    def test_no_steps(self):
        self.assertEqual(PD.apply_sample(self.S(8, 1000), self.S(9, 1000)).increments, {})
    def test_reboot_counts_from_zero(self):
        u = PD.apply_sample(self.S(8, 90000), self.S(12, 400)); self.assertTrue(u.reboot)
        self.assertEqual(u.increments, {date(2026, 11, 26): 400})
    def test_midnight_split_proportional_and_exact_total(self):
        u = PD.apply_sample(self.S(23, 1000, 25), self.S(1, 1600, 26))        # 1 ч до полуночи, 1 ч после
        self.assertEqual(u.increments, {date(2026, 11, 25): 300, date(2026, 11, 26): 300})
        u = PD.apply_sample(self.S(22, 0, 25), self.S(1, 1001, 26))           # 2 ч + 1 ч, остаток распределён
        self.assertEqual(sum(u.increments.values()), 1001)
    def test_multi_day_gap_sum_preserved(self):
        u = PD.apply_sample(self.S(20, 0, 23), self.S(8, 31000, 26))
        self.assertEqual(sum(u.increments.values()), 31000); self.assertEqual(len(u.increments), 4)
    def test_time_not_increasing_ignored(self):
        for t in (self.S(8, 2000), self.S(7, 2000)):
            u = PD.apply_sample(self.S(8, 1000), t); self.assertFalse(u.accepted)
    def test_absurd_jump_clamped(self):
        u = PD.apply_sample(self.S(8, 0), self.S(9, 10**9)); self.assertTrue(u.clamped)
        self.assertEqual(sum(u.increments.values()), PD.MAX_STEPS_PER_DAY)
    def test_invalid_samples(self):
        for bad in (PD.Sample(datetime(2026, 1, 1), -1), PD.Sample(datetime(2026, 1, 1), 1.5),
                    PD.Sample(datetime(2026, 1, 1), True), PD.Sample("x", 5), PD.Sample(datetime(2026, 1, 1), 2**41)):
            with self.assertRaises(L.ValidationError): PD.apply_sample(None, bad)


class TestLedgerStorage(unittest.TestCase):
    def setUp(self):
        self.s = Storage(); self.day = date(2026, 11, 26)
        self.gid = self.s.add_goal("Шаги", 8000, "шагов", self.day)
    def rec(self, h, c, day=26, goal=True): return self.s.record_pedometer_sample(c, datetime(2026, 11, day, h), self.gid if goal else None)
    def test_accumulates_and_updates_goal_log_without_duplicates(self):
        self.rec(8, 1000); self.rec(12, 4000); self.rec(20, 7500)
        self.assertEqual(self.s.get_daily_steps(self.day), 6500)
        self.assertEqual(self.s.totals_for_goal(self.gid)[self.day], 6500)
        self.assertEqual(len(self.s.export_rows()[1]), 1)               # одна запись, а не три
    def test_manual_log_kept_separately(self):
        self.s.add_log(self.gid, 500, self.day, self.day); self.rec(8, 0); self.rec(10, 1000)
        self.assertEqual(self.s.totals_for_goal(self.gid)[self.day], 1500)
    def test_reboot_and_midnight_in_storage(self):
        self.rec(8, 50000); self.rec(23, 52000)                          # +2000
        u = self.s.record_pedometer_sample(300, datetime(2026, 11, 27, 1), self.gid)    # перезагрузка ночью
        self.assertTrue(u.reboot); self.assertEqual(self.s.get_daily_steps(date(2026, 11, 27)) + self.s.get_daily_steps(self.day), 2300)
    def test_without_goal_still_tracks(self):
        self.rec(8, 0, goal=False); self.rec(9, 800, goal=False)
        self.assertEqual(self.s.get_daily_steps(self.day), 800); self.assertEqual(self.s.totals_for_goal(self.gid), {})
    def test_invalid_sample_changes_nothing(self):
        self.rec(8, 100)
        with self.assertRaises(L.ValidationError): self.s.record_pedometer_sample(-5, datetime(2026, 11, 26, 9), self.gid)
        self.assertEqual(self.s.get_setting("pedo_counter"), "100")
    def test_out_of_order_ignored(self):
        self.rec(10, 1000); u = self.rec(9, 5000); self.assertFalse(u.accepted)
        self.assertEqual(self.s.get_setting("pedo_counter"), "1000")
    def test_corrupt_state_rebaselines(self):
        self.s.set_setting("pedo_ts", "не дата"); self.s.set_setting("pedo_counter", "x")
        self.assertEqual(self.rec(8, 100).reason, "baseline")


class TestBackupV3(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.dir = os.path.join(self.tmp.name, "b")
        self.s = Storage(); self.gid = self.s.add_goal("Шаги", 8000, "шагов", date(2026, 11, 26))
        self.s.add_medication("Аспирин", "100 мг", "08:00, 21:00", 31); self.s.set_setting("age", "52")
        self.s.record_pedometer_sample(100, datetime(2026, 11, 26, 8), self.gid)
        self.s.record_pedometer_sample(900, datetime(2026, 11, 26, 12), self.gid)
    def tearDown(self): self.s.close(); self.tmp.cleanup()
    def snap(self, s): return (s.export_rows(), s.export_extra(), s.list_medications())
    def test_roundtrip_includes_meds_and_steps(self):
        path = B.write_backup_file(self.s, self.dir); before = self.snap(self.s)
        self.s.delete_medication(1); self.s.set_setting("age", "99")
        B.restore_backup(self.s, path, self.dir)
        self.assertEqual(self.snap(self.s), before)
        self.assertEqual(self.s.get_daily_steps(date(2026, 11, 26)), 800)
    def test_pedometer_state_not_exported_and_reset_on_restore(self):
        self.assertNotIn("pedo_ts", B.export_data(self.s)["data"]["settings"])
        path = B.write_backup_file(self.s, self.dir); B.restore_backup(self.s, path, self.dir)
        self.assertIsNone(self.s.get_setting("pedo_counter"))
    def test_v2_backup_restores_and_clears_meds(self):
        d = B.export_data(self.s)["data"]
        for k in ("medications", "medication_times", "daily_steps"): d.pop(k)
        v2 = {"app": B.APP_ID, "version": 2, "created_at": "x", "data": d, "checksum": B._checksum(d)}
        os.makedirs(self.dir, exist_ok=True); p = os.path.join(self.dir, "v2.json")
        with open(p, "w", encoding="utf-8") as f: json.dump(v2, f)
        B.restore_backup(self.s, p, self.dir)
        self.assertEqual(self.s.list_medications(), []); self.assertEqual(self.s.get_setting("age"), "52")
    def resigned(self, mut):
        d = B.export_data(self.s); mut(d["data"]); d["checksum"] = B._checksum(d["data"]); return d
    def test_bad_med_data_rejected(self):
        muts = [lambda p: p["medications"][0].update(name=""), lambda p: p["medications"][0].update(days_mask=0),
                lambda p: p["medications"][0].update(days_mask=500), lambda p: p["medications"].append(dict(p["medications"][0])),
                lambda p: p["medication_times"][0].update(medication_id=99), lambda p: p["medication_times"][0].update(at="25:00"),
                lambda p: p["medication_times"][0].update(at="8:00"), lambda p: p["medication_times"].append(dict(p["medication_times"][0])),
                lambda p: p["daily_steps"][0].update(steps=-1), lambda p: p["daily_steps"][0].update(day="вчера"),
                lambda p: p["daily_steps"].append(dict(p["daily_steps"][0])), lambda p: p.update(medications="нет")]
        for m in muts:
            with self.assertRaises(B.BackupError): B.validate_backup(self.resigned(m))


if __name__ == "__main__":
    unittest.main()
