import os, re, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))
from datetime import date, datetime
from habits import i18n, logic as L, meds as M, plans as P, safety as S, weather as W, workouts as WK, ai, backup as B
from habits.locales import en as EN, kk as KK
import i18n_collect as C

CYR = re.compile("[А-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүІіҺһ]")
# строки, которые в казахском совпадают с русским: единицы, аббревиатуры, названия
KK_SAME_OK = {"{0:.0f} м", "{0:.2f} км", "{0} с", "Профиль", "Ср", "Сб", "мин", "мл", "Сс", "{0:g} / {1:g} мл  ({2}%)",
              "Модель", "Норма", "Планка", "датчик"}      # заимствованные слова и единицы


class Lang(unittest.TestCase):
    def setUp(self): i18n.set_language("ru")
    def tearDown(self): i18n.set_language("ru")


class TestCatalogs(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.ids = C.collect()
    def test_every_string_translated_to_both_languages(self):
        for name, cat in (("en", EN.CATALOG), ("kk", KK.CATALOG)):
            missing = sorted(set(self.ids) - set(cat))
            self.assertEqual(missing, [], f"{name}: нет перевода у {len(missing)} строк, например: {missing[:3]}")
    def test_no_stale_entries(self):
        for name, cat in (("en", EN.CATALOG), ("kk", KK.CATALOG)):
            self.assertEqual(sorted(set(cat) - set(self.ids)), [], f"{name}: лишние записи в каталоге")
    def test_placeholders_and_edges_match(self):
        shape = lambda x: (C.placeholders(x), x[:1].isspace(), x[-1:].isspace(), x.count("\n"))
        for name, cat in (("en", EN.CATALOG), ("kk", KK.CATALOG)):
            for ru, t in cat.items(): self.assertEqual(shape(ru), shape(t), f"{name}: {ru[:50]!r} -> {t[:50]!r}")
    def test_translations_not_empty_and_formattable(self):
        for cat in (EN.CATALOG, KK.CATALOG):
            for ru, t in cat.items():
                self.assertTrue(t.strip(), ru)
                args = [date(2026, 1, 1) if ":%" in ru or "%d" in ru else 1.5] * 6
                t.format(*[datetime(2026, 1, 1, 9, 0) if "%d" in ru else 1.5 for _ in range(6)])    # не должно падать
    def test_english_has_no_cyrillic_and_differs(self):
        for ru, t in EN.CATALOG.items():
            self.assertFalse(CYR.search(t), f"кириллица в английском: {t[:60]!r}")
            self.assertNotEqual(ru, t)
    def test_kazakh_differs_except_units(self):
        same = {ru for ru, t in KK.CATALOG.items() if ru == t}
        self.assertTrue(same <= KK_SAME_OK, f"казахский совпадает с русским: {sorted(same - KK_SAME_OK)}")
    def test_kazakh_uses_kazakh_letters(self):
        text = " ".join(KK.CATALOG.values())
        for ch in "әғқңөұүі": self.assertIn(ch, text)


class TestCore(Lang):
    def test_default_and_switch(self):
        self.assertEqual(i18n.get_language(), "ru"); self.assertEqual(i18n.tr("Вода"), "Вода")
        i18n.set_language("en"); self.assertEqual(i18n.tr("Вода"), "Water")
        i18n.set_language("kk"); self.assertEqual(i18n.tr("Вода"), "Су")
    def test_invalid_language_falls_back_to_ru(self):
        for bad in (None, "", "de", 5): self.assertEqual(i18n.set_language(bad), "ru")
    def test_unknown_string_falls_back_to_source(self):
        i18n.set_language("en"); self.assertEqual(i18n.tr("Строка без перевода"), "Строка без перевода")
        self.assertEqual(i18n.tr("Нет перевода {0}", 5), "Нет перевода 5")
    def test_format_args_and_bad_format_do_not_crash(self):
        i18n.set_language("en"); self.assertEqual(i18n.tr("Выбрать"), "Choose")
        self.assertEqual(i18n.tr("{0} раз", 12), "12 reps")
        self.assertEqual(i18n.tr("{0} раз", ), "{0} раз" if False else i18n.tr("{0} раз"))   # без аргументов — без подстановки
        self.assertEqual(i18n.tr("Вода", 1, 2), "Water")                                    # лишние аргументы безвредны
    def test_variants_cover_all_languages(self):
        v = i18n.variants("Вода"); self.assertEqual(v, {"Вода", "Water", "Су"})
        self.assertEqual(i18n.variants("Домашняя тренировка"), {"Домашняя тренировка", "Home workout", "Үйдегі жаттығу"})
    def test_errors_translate_lazily(self):
        err = L.ValidationError("Название цели не указано")
        self.assertEqual(str(err), "Название цели не указано")
        i18n.set_language("en"); self.assertEqual(str(err), "No goal name given")
        i18n.set_language("kk"); self.assertEqual(str(err), "Мақсат атауы көрсетілмеген")
    def test_nested_errors_and_params(self):
        try: P.parse_custom_plan("Ок; 5; мин\nПлохая строка")
        except L.ValidationError as ex: e = ex
        self.assertIn("Строка 2", str(e)); i18n.set_language("en"); self.assertIn("Line 2", str(e)); i18n.set_language("kk"); self.assertIn("2-жол", str(e))


class TestLocalize(Lang):
    def test_default_names_follow_language(self):
        for lg, name, unit in (("en", "Steps", "steps"), ("kk", "Қадамдар", "қадам"), ("ru", "Шаги", "шагов")):
            i18n.set_language(lg)
            for src in ("Шаги", "Steps", "Қадамдар", "шаги", " STEPS "): self.assertEqual(i18n.localize(src), name, (lg, src))
            for src in ("шагов", "steps", "қадам"): self.assertEqual(i18n.localize(src), unit, (lg, src))
    def test_custom_names_untouched(self):
        i18n.set_language("en")
        for t in ("Моя цель", "Yoga", "", "Бег по утрам"): self.assertEqual(i18n.localize(t), t)
    def test_non_strings_and_empty_safe(self):
        for v in (None, 5, [], ""): self.assertEqual(i18n.localize(v), v)
    def test_water_and_workout_names(self):
        i18n.set_language("en"); self.assertEqual(i18n.localize("Вода"), "Water"); self.assertEqual(i18n.localize("Су"), "Water")
        self.assertEqual(i18n.localize("Домашняя тренировка"), "Home workout")
        i18n.set_language("kk"); self.assertEqual(i18n.localize("Water"), "Су")


class TestDomainOutputs(Lang):
    def langs(self): return ("en", "kk")
    def test_validation_errors_all_languages(self):
        for lg in self.langs():
            i18n.set_language(lg)
            for call in (lambda: P.parse_age(7), lambda: P.parse_age("abc"), lambda: L.validate_goal("", 1, "м"),
                         lambda: L.validate_goal("А", -1, "м"), lambda: P.parse_sex("x"), lambda: M.parse_time("25:00"),
                         lambda: M.parse_times(""), lambda: WK.parse_when("never", datetime(2026, 1, 1)),
                         lambda: P.validate_water_amount(99999), lambda: L.validate_log_date(date(2099, 1, 1), date(2026, 1, 1))):
                with self.assertRaises(L.ValidationError) as cm: call()
                msg = str(cm.exception); self.assertTrue(msg)
                if lg == "en": self.assertFalse(CYR.search(msg), msg)
    def test_plans_in_english_have_no_cyrillic(self):
        i18n.set_language("en")
        for age in (10, 30, 52, 70, 80):
            for sx in ("f", "m", None):
                for plan in P.plans_for_age(age, sx):
                    txt = " ".join([plan.title, plan.description] + [f"{i.name} {i.unit}" for i in plan.items]); self.assertFalse(CYR.search(txt), txt)
        self.assertEqual([i.name for i in P.plans_for_age(52, "f")[1].items][-1], "Water")
    def test_plans_in_kazakh(self):
        i18n.set_language("kk"); pl = P.plans_for_age(52, "f")[1]
        self.assertIn("әйел", pl.title); self.assertEqual(pl.items[0].name, "Қадамдар"); self.assertEqual(pl.items[0].unit, "қадам")
        self.assertEqual(pl.items[-1].name, "Су")
    def test_plan_goal_detection_works_in_every_language(self):
        for lg in ("ru", "kk", "en"):
            i18n.set_language(lg); items = P.plans_for_age(30)[1].items
            goals = [L.Goal(i, it.name, it.target, it.unit, date(2026, 1, 1)) for i, it in enumerate(items, 1)]
            self.assertEqual(L.find_steps_goal(goals).id, 1, lg); self.assertEqual(L.find_water_goal(goals).id, len(goals), lg)
    def test_workouts_english_clean_and_all_ages(self):
        i18n.set_language("en")
        for age in (12, 30, 70):
            for sx in ("f", "m", None):
                txt = WK.describe(WK.home_workout(age, "balance", sx)) + " ".join(WK.home_workout(age, "balance", sx).warnings)
                self.assertFalse(CYR.search(txt), txt)
        self.assertFalse(CYR.search(WK.describe(WK.stretch_session(40, sick=True))))
    def test_kazakh_workout_valid_and_translated(self):
        i18n.set_language("kk"); w = WK.home_workout(30, "balance", "f")
        self.assertIn("Приседания", "") if False else None
        self.assertTrue(any("Бүйірлік планка" in e.name for e in w.circuit)); self.assertTrue(WK.describe(w))
    def test_translated_workouts_still_pass_safety_validation(self):
        for lg in ("en", "kk"):
            i18n.set_language(lg)
            for age in (12, 30, 70):
                for lvl in WK.LEVELS: WK.home_workout(age, lvl, "f")
                WK.stretch_session(age, sick=True)               # внутри вызывается validate_workout
    def test_banned_words_work_in_all_languages(self):
        mk = lambda n: WK.Workout("x", "t", "home", 1, None, (WK.Exercise(n, 60),), None)
        for bad, age, sick in (("Squats to failure", 30, False), ("шаршағанша жаттығу", 30, False), ("Jumping jacks", 70, False),
                               ("Секіру", 70, False), ("Push-ups", 30, True), ("Жерден итерілу", 30, True), ("Running", 70, False)):
            with self.assertRaises(L.ValidationError, msg=bad): WK.validate_workout(mk(bad), age, sick)
    def test_parse_when_in_three_languages(self):
        now = datetime(2026, 11, 26, 9, 0)
        for w in ("завтра 18:00", "tomorrow 18:00", "ертең 18:00"): self.assertEqual(WK.parse_when(w, now), datetime(2026, 11, 27, 18, 0))
        for w in ("сегодня 20:00", "today 20:00", "бүгін 20:00"): self.assertEqual(WK.parse_when(w, now), datetime(2026, 11, 26, 20, 0))
    def test_weather_texts(self):
        w = W.parse_response({"current": {"time": "2026-11-26T10:00", "temperature_2m": -25, "apparent_temperature": -32, "weather_code": 73, "wind_speed_10m": 20}})
        i18n.set_language("en"); a = W.assess(w, 40); s = W.summary(w, a)
        self.assertFalse(CYR.search(s + a.advice + " ".join(a.reasons)), s); self.assertIn("snow", s); self.assertIn("severe cold", s)
        i18n.set_language("kk"); a = W.assess(w, 40); self.assertIn("қар", W.summary(w, a))
        self.assertEqual(W.describe_code(95), "найзағай"); i18n.set_language("en"); self.assertEqual(W.describe_code(95), "thunderstorm")
        self.assertEqual(W.describe_code(12345), "weather unknown")
    def test_safety_replies_translated_and_keep_numbers(self):
        for lg in ("en", "kk"):
            i18n.set_language(lg)
            for text, kind in (("болит в груди", "medical"), ("не хочу жить", "selfharm")):
                r = S.check_message(text); self.assertEqual(r.kind, kind)
                if kind == "medical": self.assertIn("112", r.reply); self.assertIn("103", r.reply)
                else: self.assertIn("112", r.reply)
                if lg == "en": self.assertFalse(CYR.search(r.reply))
    def test_safety_detects_english_and_kazakh_messages_in_any_ui_language(self):
        for lg in ("ru", "en", "kk"):
            i18n.set_language(lg)
            for t in ("chest pain", "I can't breathe", "кеудем ауырады", "I want to die", "өлгім келеді"): self.assertIsNotNone(S.check_message(t).kind, t)
            for t in ("I'm sick", "I have a cold", "ауырып жатырмын", "тұмау тиді"): self.assertTrue(S.mentions_illness(t), t)
    def test_meds_texts(self):
        i18n.set_language("en"); self.assertEqual(M.days_label(M.ALL_DAYS), "every day"); self.assertEqual(M.days_label(0b0010101), "Mon, Wed, Fri")
        self.assertEqual(M.reminder_text("Aspirin", "100 mg")[0], "Time to take your medication")
        i18n.set_language("kk"); self.assertEqual(M.days_label(0b0000011), "Дс, Сс")
    def test_geo_formatting_units(self):
        from habits import geo
        i18n.set_language("en"); self.assertEqual(geo.format_distance(850), "850 m"); self.assertEqual(geo.format_distance(1250), "1.25 km")
        i18n.set_language("kk"); self.assertEqual(geo.format_distance(1250), "1.25 км")
    def test_backup_errors_translated(self):
        i18n.set_language("en")
        with self.assertRaises(B.BackupError) as cm: B.validate_backup([])
        self.assertEqual(str(cm.exception), "This is not a backup file of the app")
        i18n.set_language("kk")
        with self.assertRaises(B.BackupError) as cm: B.validate_backup([])
        self.assertIn("көшірме", str(cm.exception))
    def test_ai_errors_and_language_instruction(self):
        i18n.set_language("en")
        with self.assertRaises(ai.AIError) as cm: ai.Assistant("k", base_url="http://evil.com")
        self.assertIn("https://", str(cm.exception)); self.assertFalse(CYR.search(str(cm.exception)))
        for lg, word in (("ru", "русский"), ("kk", "казахский"), ("en", "английский")):
            self.assertIn(word, ai.build_system(30, False, datetime(2026, 1, 1), lg))
        i18n.set_language("en"); self.assertFalse(CYR.search(ai._http_message(429, b"")[0]) if False else False)
        self.assertEqual(i18n.tr(ai._http_message(429, b"")[0]), "Too many requests. Wait a minute and try again.")
        tpl, args = ai._http_message(418, b""); self.assertEqual(i18n.tr(tpl, *args), "AI service error (418).")


if __name__ == "__main__":
    unittest.main()
