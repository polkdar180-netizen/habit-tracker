import os, sys, tempfile, unittest
from datetime import date, datetime, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from habits import backup as B, logic as L, workouts as WK
from habits.storage import Storage

NOW = datetime(2026, 11, 26, 9, 0)
TODAY = NOW.date()
def d(n): return TODAY - timedelta(days=n)


class TestHomeWorkout(unittest.TestCase):
    def test_every_age_and_level_valid_and_reasonable(self):
        for age in range(10, 81):
            for lvl in WK.LEVELS:
                w = WK.home_workout(age, lvl)
                self.assertTrue(5 <= w.minutes <= 40, (age, lvl, w.minutes))
                self.assertEqual(w.kind, "home"); self.assertIn(str(age), w.title)
    def test_seniors_have_no_jumps_or_running(self):
        for age in (65, 72, 80):
            for lvl in WK.LEVELS:
                txt = WK.describe(WK.home_workout(age, lvl)).lower()
                for bad in ("прыж", "бег", "берпи"): self.assertNotIn(bad, txt)
                self.assertLessEqual(WK.home_workout(age, lvl).rounds, 2)
                self.assertIn("опор", txt)
    def test_junior_light_has_no_jumps_but_balance_does(self):
        self.assertNotIn("Прыжки", WK.describe(WK.home_workout(14, "light")))
        self.assertIn("Прыжки", WK.describe(WK.home_workout(14, "balance")))
    def test_levels_increase_load(self):
        for age in (14, 30, 60):
            m = [WK.home_workout(age, l).minutes for l in WK.LEVELS]
            self.assertLess(m[0], m[1]); self.assertLessEqual(m[1], m[2])
    def test_bad_inputs(self):
        for age in (9, 81, "x", None):
            with self.assertRaises(L.ValidationError): WK.home_workout(age)
        with self.assertRaises(L.ValidationError): WK.home_workout(30, "extreme")
    def test_warnings_present(self):
        self.assertTrue(any("врач" in x for x in WK.home_workout(30).warnings))


class TestStretch(unittest.TestCase):
    def test_all_ages_normal_and_sick(self):
        for age in range(10, 81):
            n, s = WK.stretch_session(age), WK.stretch_session(age, sick=True)
            self.assertLessEqual(s.minutes, WK.MAX_SICK_MINUTES); self.assertLessEqual(s.minutes, n.minutes)
            self.assertEqual(s.kind, "stretch")
    def test_sick_session_is_gentle(self):
        txt = WK.describe(WK.stretch_session(40, sick=True)).lower()
        for bad in ("присед", "отжиман", "планк", "выпад", "прыж", "бег", "гантел"): self.assertNotIn(bad, txt)
        self.assertIn("сидя", txt); self.assertTrue(any("температур" in x for x in WK.stretch_session(40, True).warnings))
    def test_senior_stretch_is_seated(self):
        self.assertIn("сидя", WK.describe(WK.stretch_session(70)).lower())


def custom(names=("Ходьба",), secs=60, reps=None, rounds=1, kind="home", title="Моя тренировка", note=""):
    return WK.Workout("x", title, kind, rounds, None, tuple(WK.Exercise(n, secs, reps, note) for n in names), None)


class TestValidateWorkout(unittest.TestCase):
    def bad(self, w, age=30, sick=False):
        with self.assertRaises(L.ValidationError): WK.validate_workout(w, age, sick)
    def test_ok(self): WK.validate_workout(custom(), 30)
    def test_forbidden_phrases_any_age(self):
        for ph in ("Приседания до отказа", "Терпи боль", "Через боль", "Тренировка натощак без воды"):
            self.bad(custom((ph,)))
        self.bad(custom(("Планка",), note="пока не упадёшь"))
    def test_senior_and_sick_restrictions(self):
        self.bad(custom(("Прыжки на скакалке",)), 70); self.bad(custom(("Лёгкий бег",)), 66); self.bad(custom(("Берпи",)), 65)
        self.bad(custom(("Лёгкий бег",)), 30, sick=True); self.bad(custom(("Отжимания",)), 30, sick=True)
        WK.validate_workout(custom(("Прыжки",)), 30)                   # взрослому здоровому можно
    def test_limits(self):
        self.bad(custom(secs=4)); self.bad(custom(secs=601)); self.bad(custom(reps=0)); self.bad(custom(reps=101))
        self.bad(custom(names=tuple(f"Упр{i}" for i in range(16)))); self.bad(custom(names=()))
        self.bad(custom(title="")); self.bad(custom(title="я" * 61)); self.bad(custom(rounds=0)); self.bad(custom(rounds=5))
        self.bad(custom(rounds=3), 70); self.bad(custom(secs=600, names=("а",) * 7))          # > 60 мин
        self.bad(custom(secs=600, names=("а", "б")), 30, sick=True)                           # > 15 мин при болезни
        self.bad(custom(secs=True)); self.bad(custom(reps=True, secs=30)); self.bad(custom(kind="gym"))
        self.bad(custom(note="я" * 201))
    def test_age_validation(self):
        with self.assertRaises(L.ValidationError): WK.validate_workout(custom(), 9)
    def test_describe_lines(self):
        txt = WK.describe(WK.home_workout(30, "balance")); self.assertIn("Повторите круг 2 раза", txt)


class TestPlanned(unittest.TestCase):
    def test_validate(self):
        k, t, w = WK.validate_planned("stretch", " Растяжка ", NOW + timedelta(days=2), NOW); self.assertEqual((k, t), ("stretch", "Растяжка"))
        for kind, title, when in (("gym", "x", NOW), ("stretch", "", NOW), ("stretch", "я" * 61, NOW), ("stretch", "x", "завтра"),
                                  ("stretch", "x", NOW - timedelta(hours=1)), ("stretch", "x", NOW + timedelta(days=31))):
            with self.assertRaises(L.ValidationError): WK.validate_planned(kind, title, when, NOW)
        WK.validate_planned("home", "x", NOW + timedelta(days=30), NOW)       # граница включена
    def test_parse_when(self):
        self.assertEqual(WK.parse_when("завтра 18:30", NOW), datetime(2026, 11, 27, 18, 30))
        self.assertEqual(WK.parse_when("сегодня 20:00", NOW), datetime(2026, 11, 26, 20, 0))
        self.assertEqual(WK.parse_when("28.11 07:05", NOW), datetime(2026, 11, 28, 7, 5))
        self.assertEqual(WK.parse_when("2026-12-01 09:00", NOW), datetime(2026, 12, 1, 9, 0))
        self.assertEqual(WK.parse_when("05.01 10:00", datetime(2026, 12, 30, 9, 0)), datetime(2027, 1, 5, 10, 0))
        for bad in ("", "когда-нибудь", "25:00", "32.13 10:00", "завтра", None):
            with self.assertRaises(L.ValidationError, msg=repr(bad)): WK.parse_when(bad, NOW)
    def test_session_reminders(self):
        s = [WK.PlannedSession(1, "stretch", "Растяжка", NOW + timedelta(hours=3)), WK.PlannedSession(2, "home", "Дом", NOW - timedelta(hours=1)),
             WK.PlannedSession(3, "home", "Дом2", NOW + timedelta(days=1), done=True)]
        r = WK.session_reminders(s, NOW); self.assertEqual([x[0] for x in r], [2_000_001]); self.assertIn("самочувствие", r[0][3])


class TestRestDaysLogic(unittest.TestCase):
    def test_streak_not_broken_by_rest_days(self):
        t = {d(0): 30, d(1): 30, d(4): 30, d(5): 30}                     # d(2), d(3) — болезнь
        self.assertEqual(L.current_streak(t, 30, TODAY), 2)
        self.assertEqual(L.current_streak(t, 30, TODAY, {d(2), d(3)}), 4)
    def test_rest_today_does_not_zero_streak(self):
        t = {d(1): 30, d(2): 30}
        self.assertEqual(L.current_streak(t, 30, TODAY, {TODAY}), 2)
    def test_rest_days_do_not_add_to_streak(self):
        self.assertEqual(L.current_streak({}, 30, TODAY, {d(0), d(1), d(2)}), 0)
    def test_streak_stops_at_first_real_gap(self):
        t = {d(0): 30, d(5): 30, d(6): 30}
        self.assertEqual(L.current_streak(t, 30, TODAY, {d(3), d(4)}), 1)            # d(1), d(2) — настоящий пропуск
    def test_met_day_inside_rest_period_ignored_for_count(self):
        t = {d(0): 30, d(2): 40, d(3): 30}
        self.assertEqual(L.current_streak(t, 30, TODAY, {d(1), d(2)}), 2)            # d(0), d(3); d(2) в отдыхе
    def test_longest_with_rest(self):
        t = {d(10): 30, d(9): 30, d(6): 30, d(5): 30}
        self.assertEqual(L.longest_streak(t, 30), 2); self.assertEqual(L.longest_streak(t, 30, {d(8), d(7)}), 4)
        self.assertEqual(L.longest_streak(t, 30, {d(8)}), 2)
    def test_report_excludes_rest_from_denominator(self):
        wk = date(2026, 11, 16)                                          # понедельник
        t = {wk: 30, wk + timedelta(days=1): 30}
        r = L.weekly_report(t, 30, wk, wk + timedelta(days=4), rest_days={wk + timedelta(days=2), wk + timedelta(days=3)})
        self.assertEqual((r.days_counted, r.days_met, r.completion_percent), (3, 2, 67))
        self.assertTrue(r.days[2].rest and r.days[3].rest and not r.days[2].met)
    def test_report_rest_in_future_ignored_and_average(self):
        wk = date(2026, 11, 16)
        r = L.weekly_report({wk: 30}, 30, wk, wk + timedelta(days=1), rest_days={wk + timedelta(days=1), wk + timedelta(days=5)})
        self.assertFalse(r.days[5].rest); self.assertEqual(r.average_per_day, 15.0)
    def test_report_training_on_rest_day_counts_in_total_only(self):
        wk = date(2026, 11, 16)
        r = L.weekly_report({wk + timedelta(days=1): 50}, 30, wk, wk + timedelta(days=1), rest_days={wk + timedelta(days=1)})
        self.assertEqual((r.total, r.days_counted, r.days_met), (50, 1, 0)); self.assertEqual(r.best_day, wk + timedelta(days=1))
    def test_default_args_unchanged(self):
        self.assertEqual(L.current_streak({d(0): 30}, 30, TODAY), 1)


class TestSickStorage(unittest.TestCase):
    def setUp(self): self.s = Storage()
    def test_sick_cycle(self):
        self.assertIsNone(self.s.sick_since()); self.s.start_sick(d(3)); self.s.start_sick(d(1))     # повтор не сдвигает начало
        self.assertEqual(self.s.sick_since(), d(3))
        self.assertEqual(self.s.effective_rest_days(TODAY), {d(3), d(2), d(1), d(0)})
        self.assertEqual(self.s.end_sick(TODAY), 4); self.assertIsNone(self.s.sick_since())
        self.assertEqual(self.s.effective_rest_days(TODAY), {d(3), d(2), d(1), d(0)}); self.assertEqual(self.s.end_sick(TODAY), 0)
    def test_sick_auto_expires_after_limit(self):
        self.s.start_sick(d(30)); r = self.s.effective_rest_days(TODAY)
        self.assertEqual(len(r), 14); self.assertNotIn(TODAY, r)
        self.assertEqual(self.s.end_sick(TODAY), 14)
    def test_corrupt_sick_value(self):
        self.s.set_setting("sick_since", "вчера"); self.assertIsNone(self.s.sick_since()); self.assertEqual(self.s.effective_rest_days(TODAY), set())
    def test_manual_rest_days(self):
        self.s.add_rest_day(d(2), TODAY); self.assertEqual(self.s.effective_rest_days(TODAY), {d(2)})
        for bad in (TODAY + timedelta(days=1), d(61)):
            with self.assertRaises(L.ValidationError): self.s.add_rest_day(bad, TODAY)
        self.s.remove_rest_day(d(2)); self.assertEqual(self.s.effective_rest_days(TODAY), set())
    def test_sick_does_not_break_streak_end_to_end(self):
        gid = self.s.add_goal("Шаги", 1000, "шагов", d(10))
        for n in (0, 1, 5, 6): self.s.add_log(gid, 1000, d(n), TODAY)
        self.s.start_sick(d(4)); self.s.end_sick(d(2))                   # болел d(4)..d(2)
        rest = self.s.effective_rest_days(TODAY); t = self.s.totals_for_goal(gid)
        self.assertEqual(L.current_streak(t, 1000, TODAY, rest), 4)
        self.assertEqual(L.current_streak(t, 1000, TODAY), 2)
    def test_planned_sessions_crud(self):
        i = self.s.add_planned_session("stretch", "Растяжка", NOW + timedelta(days=1), NOW)
        self.assertEqual(self.s.list_planned_sessions()[0].title, "Растяжка")
        self.s.mark_session_done(i); self.assertEqual(self.s.list_planned_sessions(), []); self.assertEqual(len(self.s.list_planned_sessions(True)), 1)
        self.s.delete_planned_session(i); self.assertEqual(self.s.list_planned_sessions(True), [])
        with self.assertRaises(L.ValidationError): self.s.add_planned_session("stretch", "x", NOW - timedelta(days=1), NOW)


class TestBackupV4(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.dir = os.path.join(self.tmp.name, "b"); self.s = Storage()
        self.s.add_rest_day(d(2), TODAY, "sick"); self.s.add_planned_session("stretch", "Растяжка", NOW + timedelta(days=1), NOW)
        self.s.set_setting("age", "52"); self.s.set_setting("secret_ai_key", "sk-ant-TOP-SECRET"); self.s.set_setting("dev_ai_consent", "1")
    def tearDown(self): self.s.close(); self.tmp.cleanup()
    def test_roundtrip_includes_rest_and_sessions(self):
        p = B.write_backup_file(self.s, self.dir); before = self.s.export_extra()
        self.s.remove_rest_day(d(2)); self.s.delete_planned_session(1)
        B.restore_backup(self.s, p, self.dir); self.assertEqual(self.s.export_extra(), before)
    def test_secrets_never_in_backup_file(self):
        p = B.write_backup_file(self.s, self.dir)
        with open(p, encoding="utf-8") as f: raw = f.read()
        self.assertNotIn("TOP-SECRET", raw); self.assertNotIn("secret_ai_key", raw); self.assertNotIn("dev_ai_consent", raw)
    def test_restore_keeps_device_secrets_and_consents(self):
        p = B.write_backup_file(self.s, self.dir); self.s.set_setting("age", "99")
        B.restore_backup(self.s, p, self.dir)
        self.assertEqual(self.s.get_setting("secret_ai_key"), "sk-ant-TOP-SECRET"); self.assertEqual(self.s.get_setting("dev_ai_consent"), "1")
        self.assertEqual(self.s.get_setting("age"), "52")
    def test_backup_cannot_inject_secrets(self):
        d_ = B.export_data(self.s); d_["data"]["settings"]["secret_ai_key"] = "ATTACKER"; d_["checksum"] = B._checksum(d_["data"])
        os.makedirs(self.dir, exist_ok=True); import json; path = os.path.join(self.dir, "evil.json")
        with open(path, "w", encoding="utf-8") as f: json.dump(d_, f)
        B.restore_backup(self.s, path, self.dir); self.assertEqual(self.s.get_setting("secret_ai_key"), "sk-ant-TOP-SECRET")
    def test_v3_backup_restores_and_clears_new_tables(self):
        dd = B.export_data(self.s)["data"]; dd.pop("rest_days"); dd.pop("planned_sessions")
        import json; v3 = {"app": B.APP_ID, "version": 3, "created_at": "x", "data": dd, "checksum": B._checksum(dd)}
        os.makedirs(self.dir, exist_ok=True); p = os.path.join(self.dir, "v3.json")
        with open(p, "w", encoding="utf-8") as f: json.dump(v3, f)
        B.restore_backup(self.s, p, self.dir); self.assertEqual(self.s.effective_rest_days(TODAY), set()); self.assertEqual(self.s.list_planned_sessions(True), [])
    def resigned(self, mut):
        x = B.export_data(self.s); mut(x["data"]); x["checksum"] = B._checksum(x["data"]); return x
    def test_bad_data_rejected(self):
        muts = [lambda p: p["rest_days"][0].update(day="вчера"), lambda p: p["rest_days"].append(dict(p["rest_days"][0])),
                lambda p: p["rest_days"][0].update(reason="я" * 31), lambda p: p["planned_sessions"][0].update(kind="gym"),
                lambda p: p["planned_sessions"][0].update(title=""), lambda p: p["planned_sessions"][0].update(when_at="завтра"),
                lambda p: p["planned_sessions"].append(dict(p["planned_sessions"][0])), lambda p: p.update(rest_days="нет"),
                lambda p: p.update(planned_sessions=5)]
        for m in muts:
            with self.assertRaises(B.BackupError): B.validate_backup(self.resigned(m))


if __name__ == "__main__":
    unittest.main()
