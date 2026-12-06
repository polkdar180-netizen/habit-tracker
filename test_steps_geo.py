import math, os, random, sys, unittest
from datetime import datetime
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from habits import geo as G, steps as S

HZ = 20
def walk_signal(freq, seconds, amp=3.0, noise=0.0, seed=1, t0=1000.0, gravity=(0, 0, 9.81)):
    rnd = random.Random(seed)
    out = []
    for i in range(int(seconds * HZ)):
        t = t0 + i / HZ
        a = amp * math.sin(2 * math.pi * freq * t) + rnd.gauss(0, noise)
        out.append((t, gravity[0], gravity[1], gravity[2] + a))
    return out

def count(samples, det=None):
    det = det or S.StepDetector()
    for s in samples: det.feed(*s)
    return det.steps


class TestSteps(unittest.TestCase):
    def test_walking_2hz(self):
        n = count(walk_signal(2.0, 30))
        self.assertTrue(58 <= n <= 62, n)                 # ожидаем ~60
    def test_slow_walking_1hz(self):
        n = count(walk_signal(1.0, 20))
        self.assertTrue(18 <= n <= 21, n)
    def test_walking_with_noise(self):
        n = count(walk_signal(1.8, 30, noise=0.4))
        self.assertTrue(48 <= n <= 58, n)
    def test_standing_still_with_noise(self):
        self.assertEqual(count(walk_signal(2.0, 30, amp=0.0, noise=0.15)), 0)
    def test_tilted_phone_gravity_on_x(self):
        self.assertEqual(count(walk_signal(2.0, 20, amp=0.0, gravity=(9.81, 0, 0))), 0)
    def test_weak_movement_ignored(self):
        self.assertEqual(count(walk_signal(2.0, 20, amp=0.6)), 0)
    def test_step_rate_is_capped(self):
        n = count(walk_signal(8.0, 10, amp=5))           # тряска 8 Гц
        self.assertLessEqual(n, 10 * 4 + 1)
    def test_resets_are_clean(self):
        d = S.StepDetector(); count(walk_signal(2.0, 10), d); self.assertGreater(d.steps, 15)
        d.reset(); self.assertEqual(d.steps, 0)
        n = count(walk_signal(2.0, 10, t0=5000.0), d); self.assertGreater(n, 15)
    def test_garbage_samples_ignored(self):
        d = S.StepDetector()
        for bad in [(1, float("nan"), 0, 9.8), (2, 0, float("inf"), 9.8), (3, None, 0, 9.8),
                    ("a", 0, 0, 9.8), (4, True, 0, 9.8)]:
            self.assertFalse(d.feed(*bad))
        self.assertEqual(d.steps, 0)
    def test_time_going_backwards_ignored(self):
        d = S.StepDetector(); d.feed(10, 0, 0, 9.8)
        self.assertFalse(d.feed(10, 0, 0, 20)); self.assertFalse(d.feed(9, 0, 0, 20))
    def test_drop_or_shock_not_counted(self):
        d = S.StepDetector()
        for s in walk_signal(2.0, 2, amp=0.0): d.feed(*s)
        self.assertFalse(d.feed(1000 + 2.05, 0, 0, 9.81 + 80))
        self.assertEqual(d.steps, 0)
    def test_gap_keeps_steps_and_recovers(self):
        d = S.StepDetector()
        count(walk_signal(2.0, 10), d); before = d.steps
        count(walk_signal(2.0, 10, t0=2000.0), d)         # пауза в данных 990 с
        self.assertGreater(d.steps, before + 15)
    def test_bad_params(self):
        for kw in ({"low": 2, "high": 1}, {"min_interval": 0}, {"tau": 0}, {"low": 0}):
            with self.assertRaises(ValueError): S.StepDetector(**kw)

    def test_normalize_timestamp(self):
        fb = 123.0
        self.assertEqual(S.normalize_timestamp(1_780_000_000_000_000, fb), 1_780_000_000.0)   # мкс
        self.assertEqual(S.normalize_timestamp(1_780_000_000_000, fb), 1_780_000_000.0)       # мс
        self.assertEqual(S.normalize_timestamp(1_780_000_000, fb), 1_780_000_000.0)           # с
        self.assertEqual(S.normalize_timestamp(datetime(2026, 1, 1).timestamp() , fb), datetime(2026,1,1).timestamp())
        for bad in (None, "x", 0, -5, float("nan"), True): self.assertEqual(S.normalize_timestamp(bad, fb), fb)
        self.assertEqual(S.normalize_timestamp(datetime(2026, 1, 1), fb), datetime(2026, 1, 1).timestamp())


class TestGeo(unittest.TestCase):
    def test_haversine_known(self):
        self.assertAlmostEqual(G.haversine_m(0, 0, 0, 1), 111_195, delta=100)
        self.assertEqual(G.haversine_m(44.85, 65.5, 44.85, 65.5), 0)
        self.assertAlmostEqual(G.haversine_m(0, 179.9, 0, -179.9), 22_239, delta=100)   # через 180°
    def test_valid_coord(self):
        self.assertTrue(G.valid_coord(0, 0)); self.assertTrue(G.valid_coord(-90, 180))
        for bad in ((91, 0), (0, 181), (float("nan"), 0), (None, 0), ("1", 2), (True, 0)):
            self.assertFalse(G.valid_coord(*bad), bad)

    def track(self, pts, **kw):
        t = G.RouteTracker(**kw); res = []
        for i, p in enumerate(pts): res.append(t.add(p[0], p[1], 100 + i * 5, *p[2:]))
        return t, res
    def test_normal_walk(self):
        # ~11 м на шаг по широте каждые 5 с (2.2 м/с)
        pts = [(44.8 + i * 0.0001, 65.5) for i in range(11)]
        t, res = self.track(pts)
        self.assertEqual(set(res), {"accepted"}); self.assertAlmostEqual(t.distance_m, 111.2, delta=1)
        self.assertEqual(t.duration_s, 50)
    def test_jitter_ignored(self):
        t, res = self.track([(44.8, 65.5), (44.800005, 65.5), (44.8, 65.50001)])
        self.assertEqual(res, ["accepted", "jitter", "jitter"]); self.assertEqual(t.distance_m, 0)
    def test_gps_jump_rejected(self):
        t, res = self.track([(44.8, 65.5), (44.81, 65.5), (44.8001, 65.5)])
        self.assertEqual(res, ["accepted", "jump", "accepted"])
    def test_poor_accuracy_rejected_but_zero_allowed(self):
        t, res = self.track([(44.8, 65.5, 80.0), (44.8, 65.5, 0.0), (44.8002, 65.5, 12.0)])
        self.assertEqual(res, ["accuracy", "accepted", "accepted"])
    def test_invalid_inputs(self):
        t = G.RouteTracker()
        for args in ((91, 0, 1), (0, 0, float("nan")), (None, 0, 1), (0, 0, 1, -5), (0, 0, 1, "x")):
            self.assertEqual(t.add(*args), "invalid", args)
        self.assertEqual(t.add(0, 0, 1, None), "accepted")
    def test_time_not_increasing(self):
        t = G.RouteTracker(); t.add(44.8, 65.5, 100)
        self.assertEqual(t.add(44.81, 65.5, 100), "time"); self.assertEqual(t.add(44.81, 65.5, 90), "time")
    def test_reset(self):
        t, _ = self.track([(44.8, 65.5), (44.8002, 65.5)]); t.reset()
        self.assertEqual((t.points, t.distance_m, t.duration_s), ([], 0.0, 0.0))

    def test_summary_sources(self):
        t = G.RouteTracker(); t.distance_m = 700
        self.assertEqual(G.summarize_walk(500, t, 0.7, 600).source, "sensor")
        s = G.summarize_walk(0, t, 0.7, 600); self.assertEqual((s.source, s.steps), ("gps_estimate", 1000))
        t.distance_m = 20; self.assertEqual(G.summarize_walk(0, t, 0.7, 60).source, "none")
        with self.assertRaises(ValueError): G.estimate_steps(100, 0)
    def test_project_route(self):
        self.assertEqual(G.project_route([], 100, 100), [])
        self.assertEqual(G.project_route([(1, 1)], 100, 80), [(50, 40)])
        self.assertEqual(G.project_route([(1, 1), (1, 1)], 100, 80), [(50, 40), (50, 40)])
        pts = G.project_route([(44.8, 65.5), (44.81, 65.5), (44.81, 65.52)], 200, 100)
        for x, y in pts: self.assertTrue(0 <= x <= 200 and 0 <= y <= 100)
        self.assertLess(pts[1][1], pts[0][1])             # север (больший lat) — выше на экране
        self.assertGreater(pts[2][0], pts[1][0])          # восток — правее
    def test_format(self):
        self.assertEqual(G.format_distance(850), "850 м"); self.assertEqual(G.format_distance(1250), "1.25 км")
        self.assertEqual(G.format_duration(75), "01:15"); self.assertEqual(G.format_duration(3725), "1:02:05")
        self.assertEqual(G.format_duration(-5), "00:00")


if __name__ == "__main__":
    unittest.main()
