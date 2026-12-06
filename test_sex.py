import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from habits import logic as L, plans as P, workouts as W


class TestParseSex(unittest.TestCase):
    def test_values(self):
        self.assertEqual((P.parse_sex("f"), P.parse_sex("M"), P.parse_sex(" f ")), ("f", "m", "f"))
        for none in (None, "", "n"): self.assertIsNone(P.parse_sex(none))
    def test_invalid(self):
        for bad in ("x", "female", 1, True, [], "fm"):
            with self.assertRaises(L.ValidationError, msg=repr(bad)): P.parse_sex(bad)


class TestWaterBySex(unittest.TestCase):
    def test_efsa_values(self):
        self.assertEqual([P.water_ml_for_age(12, s) for s in ("f", "m", None)], [1500, 1700, 1600])
        self.assertEqual([P.water_ml_for_age(30, s) for s in ("f", "m", None)], [1600, 2000, 1800])
        self.assertEqual([P.water_ml_for_age(80, s) for s in ("f", "m", None)], [1600, 2000, 1800])   # пожилые как взрослые
    def test_age_band_boundary_13_14(self):
        self.assertEqual((P.water_ml_for_age(13, "m"), P.water_ml_for_age(14, "m")), (1700, 2000))
        self.assertEqual((P.water_ml_for_age(13, "f"), P.water_ml_for_age(14, "f")), (1500, 1600))
    def test_default_sex_unchanged(self):
        for a in (10, 13, 14, 80): self.assertEqual(P.water_ml_for_age(a), P.water_ml_for_age(a, None))
    def test_invalid_sex_rejected(self):
        with self.assertRaises(L.ValidationError): P.water_ml_for_age(30, "x")
    def test_within_goal_limits(self):
        for a in range(10, 81):
            for s in ("f", "m", None): self.assertTrue(P.MIN_WATER_TARGET <= P.water_ml_for_age(a, s) <= P.MAX_WATER_TARGET)


class TestStride(unittest.TestCase):
    def test_adult_order(self):
        f, m, n = (P.stride_length_m(30, s) for s in ("f", "m", None))
        self.assertTrue(f < n < m); self.assertEqual(n, 0.75)
    def test_children_same_for_both(self):
        for a in (10, 12, 13): self.assertEqual(P.stride_length_m(a, "f"), P.stride_length_m(a, "m"))
    def test_bounds_and_bad_input(self):
        for a in range(10, 81):
            for s in ("f", "m", None): self.assertTrue(0.5 <= P.stride_length_m(a, s) <= 0.9)
        self.assertEqual(P.stride_length_m("x", "f"), 0.7); self.assertEqual(P.stride_length_m(30, "bad"), 0.7)


class TestPlansBySex(unittest.TestCase):
    def test_every_age_and_sex_valid_and_distinct_ids(self):
        ids = set()
        for a in range(P.MIN_AGE, P.MAX_AGE + 1):
            for s in ("f", "m", None):
                for plan in P.plans_for_age(a, s):
                    for it in plan.items: L.validate_goal(it.name, it.target, it.unit)
                    self.assertNotIn(plan.id, ids); ids.add(plan.id)
        self.assertEqual(len(ids), 71 * 3 * 3)
    def test_women_get_their_own_plan(self):
        f, m = P.plans_for_age(30, "f")[1], P.plans_for_age(30, "m")[1]
        self.assertIn("женщина", f.title); self.assertIn("мужчина", m.title); self.assertNotEqual(f.items, m.items)
        self.assertEqual(f.items[0], m.items[0])                       # шаги одинаковы (ВОЗ)
        self.assertEqual(f.items[1], m.items[1])                       # минуты активности одинаковы
    def test_water_item_follows_sex(self):
        for s, ml in (("f", 1600), ("m", 2000), (None, 1800)): self.assertEqual(P.plans_for_age(30, s)[1].items[-1].target, ml)
    def test_strength_item_for_46_plus_only(self):
        has = lambda a, s: any("Силовая" in i.name for i in P.plans_for_age(a, s)[1].items)
        self.assertFalse(has(45, "f")); self.assertTrue(has(46, "f")); self.assertTrue(has(46, "m")); self.assertTrue(has(80, None))
        self.assertIn("костей и мышц", [i.name for i in P.plans_for_age(60, "f")[1].items if "Силовая" in i.name][0])
        self.assertEqual([i.name for i in P.plans_for_age(60, "m")[1].items if "Силовая" in i.name], ["Силовая зарядка"])
    def test_default_signature_still_works(self):
        self.assertEqual(P.plans_for_age(40), P.plans_for_age(40, None))
    def test_pregnancy_note_in_water_note(self):
        self.assertIn("беременност", P.WATER_NOTE)


class TestWorkoutsBySex(unittest.TestCase):
    def test_all_combinations_valid(self):
        for a in range(10, 81):
            for lvl in W.LEVELS:
                for s in ("f", "m", None):
                    w = W.home_workout(a, lvl, s); self.assertTrue(5 <= w.minutes <= 40, (a, lvl, s, w.minutes))
    def test_different_emphasis_adults_and_teens(self):
        for a in (15, 30):
            f = [e.name for e in W.home_workout(a, "balance", "f").circuit]; m = [e.name for e in W.home_workout(a, "balance", "m").circuit]
            self.assertNotEqual(f, m); self.assertIn("Боковая планка", f); self.assertNotIn("Боковая планка", m)
    def test_seniors_same_exercises_and_safe(self):
        for a in (65, 75):
            f, m = W.home_workout(a, "active", "f"), W.home_workout(a, "active", "m")
            self.assertEqual([e.name for e in f.circuit], [e.name for e in m.circuit])
            for bad in ("прыж", "бег", "берпи"): self.assertNotIn(bad, W.describe(f).lower())
    def test_load_equal_for_same_age_level(self):
        for a in (15, 30):
            self.assertLessEqual(abs(W.home_workout(a, "balance", "f").minutes - W.home_workout(a, "balance", "m").minutes), 2)
    def test_pregnancy_warning_only_women_adults(self):
        has = lambda a, s: any("беременност" in x for x in W.home_workout(a, "balance", s).warnings)
        self.assertTrue(has(30, "f")); self.assertFalse(has(30, "m")); self.assertFalse(has(30, None)); self.assertFalse(has(15, "f"))
    def test_ids_include_sex(self):
        self.assertNotEqual(W.home_workout(30, "balance", "f").id, W.home_workout(30, "balance", "m").id)
    def test_invalid_sex(self):
        with self.assertRaises(L.ValidationError): W.home_workout(30, "balance", "x")


if __name__ == "__main__":
    unittest.main()
