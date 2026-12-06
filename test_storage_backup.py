import json, os, sys, tempfile, unittest
from datetime import date, datetime, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from habits import backup as B, logic as L
from habits.storage import Storage

TODAY = date(2026, 11, 16)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "backups")
        self.s = Storage()
        self.gid = self.s.add_goal("Ходьба", "8000", "шагов", TODAY)
        self.s.add_log(self.gid, 5000, TODAY, TODAY)
        self.s.add_log(self.gid, 3500, TODAY, TODAY)
        self.s.add_log(self.gid, 9000, TODAY - timedelta(days=1), TODAY)
    def tearDown(self):
        self.s.close(); self.tmp.cleanup()


class TestStorage(Base):
    def test_totals(self):
        self.assertEqual(self.s.totals_for_goal(self.gid), {TODAY: 8500, TODAY - timedelta(days=1): 9000})
    def test_duplicate_goal_name_case_insensitive(self):
        with self.assertRaises(L.ValidationError): self.s.add_goal("ХОДЬБА", 1, "м", TODAY)
    def test_log_for_missing_goal(self):
        with self.assertRaises(L.ValidationError): self.s.add_log(999, 5, TODAY, TODAY)
    def test_invalid_log_rejected_and_not_saved(self):
        for v in (0, -3, "x"):
            with self.assertRaises(L.ValidationError): self.s.add_log(self.gid, v, TODAY, TODAY)
        with self.assertRaises(L.ValidationError):
            self.s.add_log(self.gid, 5, TODAY + timedelta(days=1), TODAY)
        self.assertEqual(self.s.totals_for_goal(self.gid)[TODAY], 8500)
    def test_delete_goal_cascades(self):
        self.s.delete_goal(self.gid)
        self.assertEqual(self.s.list_goals(), [])
        self.assertEqual(self.s.export_rows()[1], [])
    def test_settings(self):
        self.assertEqual(self.s.get_setting("x", "def"), "def")
        self.s.set_setting("x", "1"); self.s.set_setting("x", "2")
        self.assertEqual(self.s.get_setting("x"), "2")


class TestBackup(Base):
    def test_roundtrip(self):
        path = B.write_backup_file(self.s, self.dir)
        before = self.s.export_rows()
        self.s.delete_goal(self.gid)
        B.restore_backup(self.s, path, self.dir)
        self.assertEqual(self.s.export_rows(), before)
    def test_restore_into_fresh_db(self):
        path = B.write_backup_file(self.s, self.dir)
        other = Storage()
        B.restore_backup(other, path, os.path.join(self.tmp.name, "b2"))
        self.assertEqual(other.totals_for_goal(self.gid), self.s.totals_for_goal(self.gid))
    def test_empty_db_backup(self):
        e = Storage(); p = B.write_backup_file(e, self.dir, prefix="empty")
        d = B.read_backup_file(p)
        self.assertEqual((d.goals, d.logs, d.walks, d.points), ([], [], [], []))
    def test_same_second_files_do_not_overwrite(self):
        now = datetime(2026, 11, 16, 10, 0, 0)
        a = B.write_backup_file(self.s, self.dir, now); b = B.write_backup_file(self.s, self.dir, now)
        self.assertNotEqual(a, b); self.assertEqual(len(B.list_backups(self.dir)), 2)
    def test_rotation(self):
        for i in range(5):
            B.write_backup_file(self.s, self.dir, datetime(2026, 11, 16, 10, 0, i), keep=3)
        self.assertEqual(len(B.list_backups(self.dir)), 3)
    def test_list_when_no_dir(self):
        self.assertEqual(B.list_backups(os.path.join(self.tmp.name, "nope")), [])

    # --- ошибочные файлы ---
    def _write(self, text):
        os.makedirs(self.dir, exist_ok=True)
        p = os.path.join(self.dir, "bad.json")
        with open(p, "w", encoding="utf-8") as f: f.write(text)
        return p
    def test_missing_file(self):
        with self.assertRaises(B.BackupError): B.read_backup_file(os.path.join(self.dir, "x.json"))
    def test_not_json(self):
        with self.assertRaises(B.BackupError): B.read_backup_file(self._write("{не json"))
    def test_wrong_app_and_version(self):
        for obj in ([], {"app": "other"}, {"app": B.APP_ID, "version": 99}):
            with self.assertRaises(B.BackupError): B.validate_backup(obj)
    def test_tampered_data_detected(self):
        data = B.export_data(self.s)
        data["data"]["logs"][0]["value"] = 1
        with self.assertRaises(B.BackupError): B.validate_backup(data)
    def _resigned(self, mutate):
        data = B.export_data(self.s); mutate(data["data"])
        data["checksum"] = B._checksum(data["data"])
        return data
    def test_orphan_log(self):
        with self.assertRaises(B.BackupError):
            B.validate_backup(self._resigned(lambda p: p["logs"][0].update(goal_id=777)))
    def test_negative_value_and_bad_date(self):
        with self.assertRaises(B.BackupError):
            B.validate_backup(self._resigned(lambda p: p["logs"][0].update(value=-1)))
        with self.assertRaises(B.BackupError):
            B.validate_backup(self._resigned(lambda p: p["logs"][0].update(log_date="31-31-2026")))
    def test_missing_fields_and_duplicate_ids(self):
        with self.assertRaises(B.BackupError):
            B.validate_backup(self._resigned(lambda p: p["goals"][0].pop("name")))
        with self.assertRaises(B.BackupError):
            B.validate_backup(self._resigned(lambda p: p["logs"].append(dict(p["logs"][0]))))
    def test_bad_restore_leaves_db_untouched(self):
        before = self.s.export_rows()
        bad = B.export_data(self.s); bad["checksum"] = "0" * 64
        with self.assertRaises(B.BackupError): B.restore_backup(self.s, self._write(json.dumps(bad)), self.dir)
        self.assertEqual(self.s.export_rows(), before)
    def test_restore_makes_safety_copy(self):
        path = B.write_backup_file(self.s, self.dir)
        B.restore_backup(self.s, path, self.dir)
        self.assertTrue(any("before_restore" in p for p in B.list_backups(self.dir)))
    def test_replace_all_rolls_back_on_db_error(self):
        before = self.s.export_rows()
        broken_goals = [{"id": 1, "name": "A", "daily_target": 5, "unit": "м", "created_on": "2026-01-01"}] * 2
        with self.assertRaises(Exception): self.s.replace_all(broken_goals, [])
        self.assertEqual(self.s.export_rows(), before)
    def test_unwritable_directory(self):
        blocker = os.path.join(self.tmp.name, "file")
        open(blocker, "w").close()
        with self.assertRaises(B.BackupError): B.write_backup_file(self.s, os.path.join(blocker, "sub"))


if __name__ == "__main__":
    unittest.main()
