import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from habits import plans as P, logic as L


class TestAge(unittest.TestCase):
    def test_parse_ok(self):
        self.assertEqual(P.parse_age(" 25 "), 25); self.assertEqual(P.parse_age(40), 40)
        self.assertEqual((P.parse_age("10"), P.parse_age("80")), (10, 80))
    def test_out_of_range(self):
        for bad in (0, 9, 81, 150, -5, "9", "81", "99999999999999999999", "9" * 5000):
            with self.assertRaises(L.ValidationError, msg=repr(bad)): P.parse_age(bad)
    def test_not_a_number(self):
        for bad in ("", "  ", "abc", "12.5", "-3", "1e1", None, True, 12.5, [], "٣٠абв"):
            with self.assertRaises(L.ValidationError, msg=repr(bad)): P.parse_age(bad)


class TestPlansPerAge(unittest.TestCase):
    def balance(self, age): return P.plans_for_age(age)[1]
    def test_three_levels_for_every_age(self):
        for age in range(P.MIN_AGE, P.MAX_AGE + 1):
            plans = P.plans_for_age(age)
            self.assertEqual(len(plans), 3)
            self.assertEqual(len({p.id for p in plans}), 3)
            for plan in plans:
                self.assertIn(f"{age} лет", plan.title)
                for it in plan.items: L.validate_goal(it.name, it.target, it.unit)
                self.assertEqual(plan.items[0].unit, "шагов")
    def test_every_age_has_its_own_plan(self):
        seen = {}
        for age in range(P.MIN_AGE, P.MAX_AGE + 1):
            key = self.balance(age).items
            self.assertNotIn(key, seen.values(), f"возраст {age} повторяет чей-то план")
            seen[age] = key
        self.assertEqual(len(seen), 71)
    def test_steps_do_not_grow_with_age_after_18(self):
        prev = None
        for age in range(18, 81):
            steps = self.balance(age).items[0].target
            if prev is not None: self.assertLess(steps, prev, age)
            prev = steps
    def test_levels_ordered(self):
        for age in (10, 17, 18, 45, 64, 65, 80):
            light, bal, act = (p.items[0].target for p in P.plans_for_age(age))
            self.assertLess(light, bal); self.assertLessEqual(bal, act)
    def test_age_specific_content(self):
        names = lambda a: [i.name for i in self.balance(a).items]
        self.assertIn("Активные игры и спорт", names(14)); self.assertEqual(self.balance(14).items[1].target, 60)
        self.assertIn("Тренировка", names(30))
        self.assertIn("Равновесие и растяжка", names(70))
    def test_senior_caps_and_sanity(self):
        for age in range(10, 81):
            for plan in P.plans_for_age(age):
                self.assertLessEqual(plan.items[0].target, 10000 if age >= 65 else 15000)
                self.assertGreaterEqual(plan.items[0].target, 3000)
                for it in plan.items[1:-1]: self.assertTrue(5 <= it.target <= 90)   # последний пункт — вода
    def test_boundary_ages_work_and_outside_fail(self):
        P.plans_for_age(10); P.plans_for_age(80)
        for bad in (9, 81, "x", None): 
            with self.assertRaises(L.ValidationError): P.plans_for_age(bad)
    def test_stride(self):
        self.assertEqual(P.stride_length_m(10), 0.6); self.assertEqual(P.stride_length_m(30), 0.75)
        self.assertLess(P.stride_length_m(80), P.stride_length_m(45))
        for bad in (None, "abc", 5, 200): self.assertEqual(P.stride_length_m(bad), 0.7)


class TestWater(unittest.TestCase):
    def test_bands_follow_efsa(self):
        for age in range(10, 14): self.assertEqual(P.water_ml_for_age(age), 1600)
        for age in range(14, 81): self.assertEqual(P.water_ml_for_age(age), 1800)
    def test_water_in_every_plan_of_every_age_last_item(self):
        for age in range(P.MIN_AGE, P.MAX_AGE + 1):
            for plan in P.plans_for_age(age):
                last = plan.items[-1]
                self.assertEqual((last.name, last.unit, last.target), ("Вода", "мл", P.water_ml_for_age(age)))
                self.assertEqual(sum(1 for i in plan.items if i.name == "Вода"), 1)
    def test_water_outside_age_range(self):
        for bad in (9, 81, "x", None):
            with self.assertRaises(L.ValidationError): P.water_ml_for_age(bad)
    def test_amount_validation(self):
        self.assertEqual(P.validate_water_amount("250"), 250.0); self.assertEqual(P.validate_water_amount("0,5"), 0.5)
        self.assertEqual(P.validate_water_amount(P.MAX_WATER_ADD), P.MAX_WATER_ADD)
        for bad in (0, -250, "abc", "", None, float("nan"), True, P.MAX_WATER_ADD + 1, 10**6):
            with self.assertRaises(L.ValidationError, msg=repr(bad)): P.validate_water_amount(bad)
    def test_target_validation(self):
        self.assertEqual(P.validate_water_target(500), 500.0); self.assertEqual(P.validate_water_target("6000"), 6000.0)
        for bad in (499, 6001, 0, -1, "abc", None, float("inf")):
            with self.assertRaises(L.ValidationError, msg=repr(bad)): P.validate_water_target(bad)
    def test_find_water_goal(self):
        from datetime import date
        g = lambda n, u: L.Goal(1, n, 1.0, u, date(2026, 1, 1))
        self.assertEqual(L.find_water_goal([g("Шаги", "шагов"), g("ВОДА", "л")]).name, "ВОДА")
        self.assertEqual(L.find_water_goal([g("Питьё", "мл")]).name, "Питьё")
        self.assertIsNone(L.find_water_goal([g("Шаги", "шагов")])); self.assertIsNone(L.find_water_goal([]))
    def test_note_mentions_doctor(self):
        self.assertIn("врач", P.WATER_NOTE)


class TestCustomPlan(unittest.TestCase):
    def test_ok_with_blank_lines_and_comma(self):
        items = P.parse_custom_plan("Ходьба; 7000; шагов\n\n  Приседания ; 3,5 ; подхода \n")
        self.assertEqual([(i.name, i.target, i.unit) for i in items],
                         [("Ходьба", 7000.0, "шагов"), ("Приседания", 3.5, "подхода")])
    def test_empty(self):
        for bad in ("", "   \n\n", None, 5):
            with self.assertRaises(L.ValidationError): P.parse_custom_plan(bad)
    def test_wrong_format_reports_line(self):
        with self.assertRaises(L.ValidationError) as cm: P.parse_custom_plan("Ок; 5; мин\nПлохая строка")
        self.assertIn("Строка 2", str(cm.exception))
    def test_too_many_parts(self):
        with self.assertRaises(L.ValidationError): P.parse_custom_plan("а; 1; м; лишнее")
    def test_bad_number_and_empty_name(self):
        for bad in ("А; 0; м", "А; abc; м", "; 5; м", "А; 5; ", "А; -1; м"):
            with self.assertRaises(L.ValidationError, msg=bad): P.parse_custom_plan(bad)
    def test_duplicates_case_insensitive(self):
        with self.assertRaises(L.ValidationError): P.parse_custom_plan("Бег; 1; км\nБЕГ; 2; км")
    def test_limit(self):
        ok = "\n".join(f"Цель{i}; 1; м" for i in range(P.MAX_PLAN_ITEMS))
        self.assertEqual(len(P.parse_custom_plan(ok)), P.MAX_PLAN_ITEMS)
        with self.assertRaises(L.ValidationError): P.parse_custom_plan(ok + "\nЛишняя; 1; м")
    def test_title(self):
        self.assertEqual(P.validate_plan_title("  "), P.DEFAULT_CUSTOM_TITLE)
        self.assertEqual(P.validate_plan_title(" Мой   день "), "Мой день")
        with self.assertRaises(L.ValidationError): P.validate_plan_title("я" * 41)


if __name__ == "__main__":
    unittest.main()
