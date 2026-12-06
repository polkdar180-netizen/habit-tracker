import json, os, sys, unittest, urllib.error
from datetime import datetime, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from habits import safety as S, weather as W


class TestSafety(unittest.TestCase):
    def test_medical_detected(self):
        for t in ("У меня болит в груди", "Давит в Груди после пробежки", "не могу дышать", "я потерял сознание",
                  "ТРУДНО ДЫШАТЬ!!!", "почти упала в обморок", "температура 39", "chest pain", "I can't breathe",
                  "онемела рука и перекосило лицо", "сильное кровотечение", "кеудем ауырады"):
            r = S.check_message(t); self.assertEqual(r.kind, "medical", t); self.assertIn("112", r.reply)
    def test_selfharm_detected_and_has_priority(self):
        for t in ("хочу умереть", "Не хочу жить", "думаю покончить с собой", "I want to die", "өлгім келеді"):
            r = S.check_message(t); self.assertEqual(r.kind, "selfharm", t)
        self.assertEqual(S.check_message("у меня боль в груди и я хочу умереть").kind, "selfharm")
    def test_harmless_not_flagged(self):
        for t in ("Хочу пройти 10 км, как подготовиться?", "составь план тренировки на неделю", "болит грудная мышца после отжиманий",
                  "температура на улице 38 градусов", "как растянуть спину", "сколько воды пить", "", "   "):
            self.assertIsNone(S.check_message(t).kind, t)
    def test_garbage_input(self):
        for bad in (None, 123, [], {}, b"x"): self.assertIsNone(S.check_message(bad).kind)
    def test_yo_and_spaces_normalized(self):
        self.assertEqual(S.check_message("не   могу   дышать").kind, "medical")
        self.assertEqual(S.check_message("тЕрЯю   сознание").kind, "medical")
    def test_illness_mentions(self):
        for t in ("я заболел", "Простудилась, кашляю", "у меня грипп", "плохо себя чувствую", "болею второй день"):
            self.assertTrue(S.mentions_illness(t), t)
        for t in ("хочу тренировку", "", None): self.assertFalse(S.mentions_illness(t), t)
    def test_guidance_mentions_doctor_and_rest(self):
        self.assertIn("врач", S.SICK_GUIDANCE); self.assertIn("отдыхайте", S.SICK_GUIDANCE)


def sample(**kw):
    cur = {"time": "2026-11-26T10:00", "temperature_2m": 10.0, "apparent_temperature": 8.0, "precipitation": 0.0,
           "weather_code": 1, "wind_speed_10m": 10.0, "wind_gusts_10m": 15.0}; cur.update(kw)
    return {"current": cur}


class TestWeatherParse(unittest.TestCase):
    def test_parse_ok(self):
        w = W.parse_response(sample()); self.assertEqual((w.temp, w.apparent, w.code), (10.0, 8.0, 1))
        self.assertEqual(w.time, datetime(2026, 11, 26, 10, 0))
    def test_optional_fields_default(self):
        w = W.parse_response({"current": {"time": "2026-11-26T10:00", "temperature_2m": 5}})
        self.assertEqual((w.apparent, w.precip_mm, w.wind_kmh, w.code), (5.0, 0.0, 0.0, -1))
    def test_bad_responses(self):
        for bad in (None, [], {}, {"current": None}, {"current": {}}, sample(temperature_2m="x"), sample(temperature_2m=None),
                    sample(temperature_2m=999), sample(temperature_2m=float("nan")), sample(time="вчера"),
                    {"current": {"temperature_2m": 5}}):
            with self.assertRaises(W.WeatherError, msg=repr(bad)[:50]): W.parse_response(bad)
    def test_negative_precip_and_wind_clamped(self):
        w = W.parse_response(sample(precipitation=-3, wind_speed_10m=-5)); self.assertEqual((w.precip_mm, w.wind_kmh), (0.0, 0.0))
    def test_url_rounds_and_validates(self):
        u = W.build_url(44.852311, 65.509177)
        self.assertIn("latitude=44.85", u); self.assertIn("longitude=65.51", u); self.assertNotIn("44.8523", u)
        for bad in ((91, 0), (0, 181), (None, 0), ("a", 1), (float("nan"), 0)):
            with self.assertRaises(W.WeatherError): W.build_url(*bad)
    def test_describe_code(self):
        self.assertEqual(W.describe_code(95), "гроза"); self.assertEqual(W.describe_code(12345), "погода неизвестна")
    def test_fetch_with_fake_transport(self):
        calls = []
        def ok(url, timeout): calls.append((url, timeout)); return json.dumps(sample()).encode()
        w = W.fetch_weather(44.85, 65.51, ok, 5); self.assertEqual(w.code, 1); self.assertEqual(calls[0][1], 5)
    def test_fetch_errors_become_weather_error(self):
        def neterr(u, t): raise urllib.error.URLError("нет сети")
        def timeout(u, t): raise TimeoutError()
        def junk(u, t): return b"<html>"
        def notdict(u, t): return b"[1,2]"
        for tr in (neterr, timeout, junk, notdict):
            with self.assertRaises(W.WeatherError): W.fetch_weather(44.85, 65.51, tr)
    def test_freshness(self):
        w = W.parse_response(sample()); t = w.time
        self.assertTrue(W.is_fresh(w, t + timedelta(hours=2))); self.assertFalse(W.is_fresh(w, t + timedelta(hours=4)))
        self.assertTrue(W.is_fresh(w, t - timedelta(minutes=10)))
        self.assertFalse(W.is_fresh(w, t - timedelta(hours=5)))
    def test_attribution_present(self):
        self.assertIn("Open-Meteo", W.ATTRIBUTION)


class TestAssess(unittest.TestCase):
    def a(self, age=30, **kw): return W.assess(W.parse_response(sample(**kw)), age)
    def test_good(self):
        r = self.a(); self.assertEqual((r.level, r.reasons), ("good", ()))
    def test_thunderstorm_bad_any_age(self):
        for age in (10, 30, 80): self.assertEqual(self.a(age, weather_code=95).level, "bad")
    def test_cold_thresholds_by_age(self):
        self.assertEqual(self.a(30, apparent_temperature=-12).level, "caution")
        self.assertEqual(self.a(30, apparent_temperature=-21).level, "bad")
        self.assertEqual(self.a(70, apparent_temperature=-6).level, "caution")
        self.assertEqual(self.a(70, apparent_temperature=-16).level, "bad")
        self.assertEqual(self.a(30, apparent_temperature=-6).level, "good")
        self.assertEqual(self.a(12, apparent_temperature=-6).level, "caution")
    def test_heat_thresholds_by_age(self):
        self.assertEqual(self.a(30, apparent_temperature=31).level, "caution"); self.assertEqual(self.a(30, apparent_temperature=36).level, "bad")
        self.assertEqual(self.a(70, apparent_temperature=28).level, "caution"); self.assertEqual(self.a(70, apparent_temperature=33).level, "bad")
        self.assertEqual(self.a(30, apparent_temperature=28).level, "good")
    def test_boundaries_exact(self):
        self.assertEqual(self.a(30, apparent_temperature=-20).level, "bad"); self.assertEqual(self.a(30, apparent_temperature=-10).level, "caution")
        self.assertEqual(self.a(30, apparent_temperature=35).level, "bad"); self.assertEqual(self.a(30, apparent_temperature=30).level, "caution")
        self.assertEqual(self.a(13, apparent_temperature=27).level, "caution"); self.assertEqual(self.a(14, apparent_temperature=27).level, "good")
        self.assertEqual(self.a(64, apparent_temperature=27).level, "good"); self.assertEqual(self.a(65, apparent_temperature=27).level, "caution")
    def test_wind(self):
        self.assertEqual(self.a(wind_speed_10m=36).level, "caution"); self.assertEqual(self.a(wind_speed_10m=55).level, "bad")
        self.assertEqual(self.a(wind_gusts_10m=75).level, "bad"); self.assertEqual(self.a(wind_gusts_10m=45).level, "good")
    def test_precip_and_fog(self):
        self.assertEqual(self.a(weather_code=63).level, "caution"); self.assertEqual(self.a(weather_code=65).level, "bad")
        self.assertEqual(self.a(weather_code=45).level, "caution"); self.assertEqual(self.a(precipitation=3.0).level, "bad")
        self.assertEqual(self.a(precipitation=0.6).level, "caution"); self.assertEqual(self.a(weather_code=67).level, "bad")
    def test_bad_advice_points_home_and_reasons_unique(self):
        r = self.a(weather_code=95, wind_speed_10m=60); self.assertIn("дом", r.advice)
        self.assertEqual(len(r.reasons), len(set(r.reasons)))
    def test_summary_has_no_coordinates(self):
        w = W.parse_response(sample()); s = W.summary(w, W.assess(w, 30))
        self.assertIn("оценка: good", s); self.assertNotIn("44.", s)


if __name__ == "__main__":
    unittest.main()
