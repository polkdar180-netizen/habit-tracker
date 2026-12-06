import json, os, sys, tempfile, unittest
from datetime import date, datetime, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from habits import backup as B, geo as G, logic as L, plans as P
from habits.storage import Storage

T0 = datetime(2026, 11, 16, 9, 0, 0)
TODAY = T0.date()
def pts(n=5):
    return [G.RoutePoint(44.8 + i * 0.0002, 65.5, 1000.0 + i * 5, 8.0) for i in range(n)]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.dir = os.path.join(self.tmp.name, "b")
        self.s = Storage()
        self.gid = self.s.add_goal("Шаги", 8000, "шагов", TODAY)
    def tearDown(self): self.s.close(); self.tmp.cleanup()
    def walk(self, steps=1200, points=None, goal=True):
        return self.s.save_walk(T0, T0 + timedelta(minutes=20), steps, 900.0, 1200.0, "sensor",
                                pts() if points is None else points, self.gid if goal else None)


class TestWalks(Base):
    def test_save_and_read(self):
        wid = self.walk()
        w = self.s.list_walks()[0]
        self.assertEqual((w["id"], w["steps"], w["source"]), (wid, 1200, "sensor"))
        self.assertEqual(len(self.s.get_walk_points(wid)), 5)
        self.assertEqual(self.s.totals_for_goal(self.gid)[TODAY], 1200)   # шаги попали в цель
    def test_two_walks_add_up(self):
        self.walk(1000); self.walk(500)
        self.assertEqual(self.s.totals_for_goal(self.gid)[TODAY], 1500)
    def test_zero_steps_no_log(self):
        self.walk(0); self.assertEqual(self.s.totals_for_goal(self.gid), {})
    def test_no_goal_still_saves_walk(self):
        self.walk(goal=False); self.assertEqual(len(self.s.list_walks()), 1); self.assertEqual(self.s.totals_for_goal(self.gid), {})
    def test_delete_walk_keeps_history_removes_points(self):
        wid = self.walk(); self.s.delete_walk(wid)
        self.assertEqual(self.s.list_walks(), []); self.assertEqual(self.s.get_walk_points(wid), [])
        self.assertEqual(self.s.totals_for_goal(self.gid)[TODAY], 1200)
    def test_invalid_walks_rejected_and_nothing_saved(self):
        good = dict(started_at=T0, ended_at=T0 + timedelta(minutes=5), steps=10, distance_m=5.0,
                    duration_s=300.0, source="sensor", points=[])
        bads = [dict(ended_at=T0 - timedelta(seconds=1)), dict(steps=-1), dict(steps=1.5), dict(steps=True),
                dict(steps=10**7), dict(distance_m=-1.0), dict(distance_m=float("nan")), dict(duration_s=10**7),
                dict(source="magic"), dict(started_at="вчера"),
                dict(points=[G.RoutePoint(95, 0, 1)]), dict(points=pts(1) * 20_001)]
        for b in bads:
            with self.assertRaises(L.ValidationError, msg=str(b)[:60]): self.s.save_walk(**{**good, **b})
        self.assertEqual(self.s.list_walks(), [])
    def test_future_day_walk_rejected(self):
        with self.assertRaises(L.ValidationError):
            self.s.save_walk(datetime.now() + timedelta(days=2), datetime.now() + timedelta(days=2, minutes=1), 5, 1.0, 60.0, "sensor", [], self.gid)
        self.assertEqual(self.s.list_walks(), [])
    def test_transaction_rolls_back(self):
        class Bad: lat = 44.8; lon = 65.5; ts = None; accuracy = 1.0     # ts NOT NULL -> ошибка БД
        with self.assertRaises(Exception): self.walk(points=[Bad()])
        self.assertEqual(self.s.list_walks(), []); self.assertEqual(self.s.totals_for_goal(self.gid), {})


class TestPlanApply(Base):
    def test_apply_creates_and_updates(self):
        items = P.plans_for_age(30)[1].items          # Шаги 9100, Тренировка, Растяжка, Вода
        self.assertEqual(self.s.apply_plan(items, TODAY), (3, 1))     # «Шаги» уже есть -> обновлена
        names = {g.name: g.daily_target for g in self.s.list_goals()}
        self.assertEqual(names, {"Шаги": 9100.0, "Тренировка": 40.0, "Растяжка": 10.0, "Вода": 1800.0})
    def test_switching_plan_keeps_history(self):
        self.s.add_log(self.gid, 5000, TODAY, TODAY)
        self.s.apply_plan(P.plans_for_age(75)[0].items, TODAY)         # лёгкий план 75 лет
        self.assertEqual(self.s.get_goal(self.gid).daily_target, P.plans_for_age(75)[0].items[0].target)
        self.assertEqual(self.s.totals_for_goal(self.gid)[TODAY], 5000)
    def test_case_insensitive_match_cyrillic(self):
        self.s.apply_plan([P.PlanItem("ШАГИ", 3000, "шагов")], TODAY); self.assertEqual(len(self.s.list_goals()), 1)
    def test_custom_plan_flow(self):
        items = P.parse_custom_plan("Ходьба; 7000; шагов\nОтжимания; 20; раз")
        self.assertEqual(self.s.apply_plan(items, TODAY), (2, 0))
    def test_empty_or_invalid_plan(self):
        with self.assertRaises(L.ValidationError): self.s.apply_plan([], TODAY)
        before = self.s.list_goals()
        with self.assertRaises(L.ValidationError):
            self.s.apply_plan([P.PlanItem("Ок", 5, "м"), P.PlanItem("Плохо", -1, "м")], TODAY)
        self.assertEqual(self.s.list_goals(), before)                 # частично не применяется
    def test_find_steps_goal(self):
        self.assertEqual(L.find_steps_goal(self.s.list_goals()).id, self.gid)
        self.assertIsNone(L.find_steps_goal([]))
    def test_profile_settings(self):
        self.s.set_setting("age", 25); self.assertEqual(self.s.get_setting("age"), "25")
        self.s.delete_setting("age"); self.assertIsNone(self.s.get_setting("age"))
        self.s.delete_setting("age")                                  # повторное удаление безопасно


class TestBackupV2(Base):
    def setUp(self):
        super().setUp()
        self.s.set_setting("age", "25"); self.s.set_setting("plan", "Баланс · 25 лет")
        self.walk(); self.s.add_log(self.gid, 100, TODAY, TODAY)
    def snapshot(self, s): return (s.export_rows(), s.export_extra())
    def test_roundtrip_everything(self):
        path = B.write_backup_file(self.s, self.dir); before = self.snapshot(self.s)
        self.s.delete_goal(self.gid); self.s.set_setting("age", "99"); self.s.delete_walk(1)
        B.restore_backup(self.s, path, self.dir)
        self.assertEqual(self.snapshot(self.s), before)
        self.assertEqual(self.s.get_setting("plan"), "Баланс · 25 лет")
    def test_restore_on_new_device(self):
        path = B.write_backup_file(self.s, self.dir); other = Storage()
        B.restore_backup(other, path, os.path.join(self.tmp.name, "o"))
        self.assertEqual(self.snapshot(other), self.snapshot(self.s))
    def test_v1_backup_still_restores(self):
        goals, logs = self.s.export_rows()
        payload = {"goals": goals, "logs": logs}
        v1 = {"app": B.APP_ID, "version": 1, "created_at": "2026-01-01T00:00:00", "data": payload,
              "checksum": B._checksum(payload)}
        os.makedirs(self.dir, exist_ok=True); p = os.path.join(self.dir, "old.json")
        with open(p, "w", encoding="utf-8") as f: json.dump(v1, f)
        B.restore_backup(self.s, p, self.dir)
        self.assertEqual(self.s.list_walks(), [])                       # прогулок в v1 нет
        self.assertEqual(self.s.get_setting("age"), "25")               # профиль не потерян
        self.assertEqual(self.s.totals_for_goal(self.gid)[TODAY], 1300)
    def resigned(self, mutate):
        d = B.export_data(self.s); mutate(d["data"]); d["checksum"] = B._checksum(d["data"]); return d
    def test_bad_walk_data_rejected(self):
        muts = [lambda p: p["walks"][0].update(steps=-5), lambda p: p["walks"][0].update(source="x"),
                lambda p: p["walks"][0].update(started_at="не дата"), lambda p: p["walks"][0].update(distance_m=float("inf")),
                lambda p: p["walks"].append(dict(p["walks"][0])),
                lambda p: p["route_points"][0].update(walk_id=999), lambda p: p["route_points"][0].update(lat=123),
                lambda p: p["route_points"][0].update(ts="x"), lambda p: p["route_points"][0].pop("lon"),
                lambda p: p["settings"].update({"k": 5}), lambda p: p.update(settings=[1]),
                lambda p: p.update(walks="нет")]
        for m in muts:
            with self.assertRaises(B.BackupError): B.validate_backup(self.resigned(m))
    def test_bad_restore_keeps_walks(self):
        before = self.snapshot(self.s)
        bad = self.resigned(lambda p: p["route_points"][0].update(lat=500))
        os.makedirs(self.dir, exist_ok=True); path = os.path.join(self.dir, "bad.json")
        with open(path, "w", encoding="utf-8") as f: json.dump(bad, f)
        with self.assertRaises(B.BackupError): B.restore_backup(self.s, path, self.dir)
        self.assertEqual(self.snapshot(self.s), before)
    def test_tamper_walk_detected_by_checksum(self):
        d = B.export_data(self.s); d["data"]["walks"][0]["steps"] = 999999
        with self.assertRaises(B.BackupError): B.validate_backup(d)


if __name__ == "__main__":
    unittest.main()
