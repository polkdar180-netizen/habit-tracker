import os, sys, unittest
from datetime import date, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from habits import logic as L

TODAY = date(2026, 11, 16)  # понедельник
def d(n): return TODAY - timedelta(days=n)


class TestValidation(unittest.TestCase):
    def test_goal_ok_and_normalized(self):
        self.assertEqual(L.validate_goal("  Бег   утром ", "30,5", " мин "), ("Бег утром", 30.5, "мин"))
    def test_empty_name(self):
        for bad in ("", "   ", None, 5):
            with self.assertRaises(L.ValidationError): L.validate_goal(bad, 10, "мин")
    def test_long_name_boundary(self):
        L.validate_goal("а" * L.MAX_NAME_LEN, 1, "м")
        with self.assertRaises(L.ValidationError): L.validate_goal("а" * (L.MAX_NAME_LEN + 1), 1, "м")
    def test_empty_unit(self):
        with self.assertRaises(L.ValidationError): L.validate_goal("Шаги", 1, " ")
    def test_bad_numbers(self):
        for bad in (0, -1, "abc", "", None, float("nan"), float("inf"), True, L.MAX_VALUE + 1, "1e999"):
            with self.assertRaises(L.ValidationError, msg=repr(bad)): L.validate_log_value(bad)
    def test_number_boundaries(self):
        self.assertEqual(L.validate_log_value(L.MAX_VALUE), L.MAX_VALUE)
        self.assertEqual(L.validate_log_value("0,01"), 0.01)
    def test_date_rules(self):
        self.assertEqual(L.validate_log_date(TODAY, TODAY), TODAY)
        L.validate_log_date(d(L.MAX_BACKDAYS), TODAY)
        with self.assertRaises(L.ValidationError): L.validate_log_date(TODAY + timedelta(days=1), TODAY)
        with self.assertRaises(L.ValidationError): L.validate_log_date(d(L.MAX_BACKDAYS + 1), TODAY)
        with self.assertRaises(L.ValidationError): L.validate_log_date("2026-01-01", TODAY)


class TestCalc(unittest.TestCase):
    def test_sum_by_day(self):
        self.assertEqual(L.sum_by_day([(TODAY, 10), (TODAY, 5.5), (d(1), 3)]), {TODAY: 15.5, d(1): 3})
        self.assertEqual(L.sum_by_day([]), {})
    def test_is_met_and_float_noise(self):
        self.assertTrue(L.is_met(30, 30))
        self.assertTrue(L.is_met(0.1 + 0.2, 0.3))   # погрешность float
        self.assertFalse(L.is_met(29.99, 30))
    def test_bad_target(self):
        for bad in (0, -5, float("nan"), None, "x"):
            with self.assertRaises(L.ValidationError): L.is_met(1, bad)
    def test_progress(self):
        self.assertEqual(L.progress_percent(0, 30), 0)
        self.assertEqual(L.progress_percent(15, 30), 50)
        self.assertEqual(L.progress_percent(29.99, 30), 99)
        self.assertEqual(L.progress_percent(500, 30), 100)


class TestStreaks(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(L.current_streak({}, 30, TODAY), 0)
        self.assertEqual(L.longest_streak({}, 30), 0)
    def test_today_met(self):
        t = {TODAY: 30, d(1): 40, d(2): 31}
        self.assertEqual(L.current_streak(t, 30, TODAY), 3)
    def test_today_not_yet_does_not_break(self):
        t = {TODAY: 5, d(1): 30, d(2): 30}
        self.assertEqual(L.current_streak(t, 30, TODAY), 2)
    def test_yesterday_missed_breaks(self):
        t = {d(2): 30, d(3): 30}
        self.assertEqual(L.current_streak(t, 30, TODAY), 0)
    def test_gap_stops_streak(self):
        t = {TODAY: 30, d(1): 30, d(3): 30, d(4): 30, d(5): 30}
        self.assertEqual(L.current_streak(t, 30, TODAY), 2)
        self.assertEqual(L.longest_streak(t, 30), 3)
    def test_partial_day_not_counted(self):
        self.assertEqual(L.current_streak({TODAY: 29, d(1): 29}, 30, TODAY), 0)
    def test_long_streak_over_month_and_year_boundary(self):
        t = {date(2026, 1, 1) + timedelta(days=i): 30 for i in range(400)}
        self.assertEqual(L.longest_streak(t, 30), 400)
        self.assertEqual(L.current_streak(t, 30, date(2026, 1, 1) + timedelta(days=399)), 400)


class TestWeekly(unittest.TestCase):
    def test_week_start(self):
        self.assertEqual(L.week_start(date(2026, 11, 22)), date(2026, 11, 16))  # воскресенье
        self.assertEqual(L.week_start(TODAY), TODAY)
    def test_empty_week(self):
        r = L.weekly_report({}, 30, TODAY, TODAY)
        self.assertEqual((r.total, r.days_met, r.days_counted, r.completion_percent), (0, 0, 1, 0))
        self.assertIsNone(r.best_day); self.assertIsNone(r.change_percent)
    def test_full_past_week(self):
        week = date(2026, 11, 9)
        t = {week + timedelta(days=i): 30 for i in range(5)}
        t[week + timedelta(days=5)] = 10
        r = L.weekly_report(t, 30, week, TODAY)
        self.assertEqual((r.days_counted, r.days_met, r.total), (7, 5, 160))
        self.assertEqual(r.completion_percent, 71)
        self.assertEqual(r.best_day, week)   # при равенстве — самый ранний
    def test_future_days_excluded(self):
        r = L.weekly_report({TODAY: 30}, 30, TODAY, TODAY)
        self.assertEqual(r.days_counted, 1); self.assertEqual(r.completion_percent, 100)
        self.assertTrue(all(x.in_future for x in r.days[1:]))
    def test_future_week(self):
        r = L.weekly_report({}, 30, TODAY + timedelta(days=14), TODAY)
        self.assertEqual((r.days_counted, r.completion_percent, r.average_per_day), (0, 0, 0.0))
    def test_change_vs_previous_week(self):
        prev = date(2026, 11, 9)
        t = {prev: 100, TODAY: 150}
        r = L.weekly_report(t, 30, TODAY, TODAY)
        self.assertEqual(r.previous_total, 100); self.assertEqual(r.change_percent, 50.0)
    def test_bad_target(self):
        with self.assertRaises(L.ValidationError): L.weekly_report({}, 0, TODAY, TODAY)


if __name__ == "__main__":
    unittest.main()
