"""«Холостой» прогон интерфейса с заглушкой Flet: ловит опечатки и ошибки логики в main.py.
НЕ проверяет совместимость с настоящим Flet и работу датчиков/GPS/уведомлений."""
import asyncio, json, os, sys, tempfile, types, unittest
from datetime import date, datetime
from unittest.mock import MagicMock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

FT = MagicMock(name="flet")
sys.modules["flet"] = FT; sys.modules["flet.canvas"] = MagicMock()
class _Pos: latitude, longitude, accuracy = 44.85, 65.51, 10.0
class _Geo:
    def __init__(self, *a, **k): pass
    async def request_permission(self): return "GRANTED"
    async def get_current_position(self): return _Pos()
geomod = types.ModuleType("flet_geolocator"); geomod.Geolocator = _Geo
geomod.GeolocatorConfiguration = MagicMock(); geomod.GeolocatorPositionAccuracy = MagicMock()
sys.modules["flet_geolocator"] = geomod
import main as app
from habits import ai, i18n, plans, weather
from habits.storage import Storage

ORIG_ASSISTANT = ai.Assistant            # настоящий класс: подмену восстанавливаем после каждого теста
BAD = weather.Weather(datetime.now(), -25.0, -32.0, 0.0, 73, 20.0, 30.0)


def prepare(**settings):
    d = tempfile.mkdtemp(); os.environ["FLET_APP_STORAGE_DATA"] = d
    st = Storage(os.path.join(d, "habits.db")); st.set_setting("lang", "ru"); st.set_setting("age", "52"); st.set_setting("plan", "Баланс")
    st.apply_plan(plans.plans_for_age(52)[1].items, date.today())
    for k, v in settings.items(): st.set_setting(k, v)
    st.close(); return d


def texts(mock, key="content"):
    return [c.kwargs.get(key) for c in mock.call_args_list] + [c.args[0] for c in mock.call_args_list if c.args and isinstance(c.args[0], str)]


async def start(d, fake_transport=None):
    FT.reset_mock()
    page = MagicMock(); page.services = []; tasks = []
    page.run_task = lambda fn, *a: tasks.append(asyncio.ensure_future(fn(*a)))
    if fake_transport:
        app.ai.Assistant = lambda k, u, m: ORIG_ASSISTANT(k, u, m, transport=fake_transport, now=datetime.now)
    await app.main(page)
    await asyncio.sleep(0.05)
    on_nav = FT.NavigationBar.call_args.kwargs["on_change"]
    def go(i):
        e = MagicMock(); e.control.selected_index = i; on_nav(e)
    return page, tasks, go


CYR = __import__("re").compile("[А-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүІіҺһ]")
# статичные многоязычные подписи (выбор языка) — допустимы в любом режиме
ALLOWED_MIXED = {"Тілді таңдаңыз · Выберите язык · Choose language", "Язык · Тіл · Language", "Русский", "Қазақша",
                 "Тілді кейін Профильден өзгертуге болады · Язык можно сменить позже в Профиле · You can change the language later in Profile"}


class TestSmoke(unittest.TestCase):
    def setUp(self): i18n.set_language("ru")
    def tearDown(self):
        i18n.set_language("ru")
        app.ai.Assistant = ORIG_ASSISTANT

    def test_all_tabs_render_with_consents(self):
        async def run():
            d = prepare(dev_weather_consent="1", dev_ai_consent="1", secret_ai_key="k")
            page, tasks, go = await start(d)
            for i in range(5): go(i)
            for t in tasks: t.cancel()
        asyncio.run(run())

    def test_bad_weather_shows_home_workout_button_and_workout_screen(self):
        async def run():
            real = weather.fetch_weather; weather.fetch_weather = lambda lat, lon: BAD
            try:
                page, tasks, go = await start(prepare(dev_weather_consent="1"))
                go(1); FT.FilledButton.reset_mock(); go(0)
                labels = texts(FT.FilledButton)
                self.assertIn("🏠 Домашняя тренировка", labels)
                btn = next(c for c in FT.FilledButton.call_args_list if c.kwargs.get("content") == "🏠 Домашняя тренировка")
                FT.Text.reset_mock(); btn.kwargs["on_click"](MagicMock())
                shown = " ".join(str(x) for x in texts(FT.Text, "value") + [c.args[0] for c in FT.Text.call_args_list if c.args])
                self.assertIn("Повторите круг", shown); self.assertIn("52 лет", shown)
                for t in tasks: t.cancel()
            finally: weather.fetch_weather = real
        asyncio.run(run())

    def test_weather_off_shows_enable_card_and_no_network(self):
        async def run():
            real = weather.fetch_weather; weather.fetch_weather = lambda *a: (_ for _ in ()).throw(AssertionError("сеть без согласия!"))
            try:
                page, tasks, go = await start(prepare()); go(0)
                self.assertIn("Включить", texts(FT.FilledTonalButton))
                for t in tasks: t.cancel()
            finally: weather.fetch_weather = real
        asyncio.run(run())

    def test_sick_mode_on_and_stretch_screen(self):
        async def run():
            d = prepare(); page, tasks, go = await start(d); go(0)
            btn = next(c for c in FT.OutlinedButton.call_args_list if c.kwargs.get("content") == "🤒 Я болею")
            FT.FilledButton.reset_mock(); btn.kwargs["on_click"](MagicMock())
            yes = next(c for c in FT.FilledButton.call_args_list if c.kwargs.get("content") == "Включить")
            yes.kwargs["on_click"](MagicMock())
            st = Storage(os.path.join(d, "habits.db")); self.assertEqual(st.sick_since(), date.today()); st.close()
            FT.OutlinedButton.reset_mock(); go(0)
            self.assertIn("Растяжка для выздоровления", texts(FT.OutlinedButton)); self.assertIn("Мне лучше", texts(FT.FilledButton))
            for t in tasks: t.cancel()
        asyncio.run(run())

    def test_assistant_needs_consent_then_key(self):
        async def run():
            page, tasks, go = await start(prepare()); go(2); self.assertIn("Согласен(на)", texts(FT.FilledButton)); FT.FilledButton.reset_mock()
            for t in tasks: t.cancel()
            page, tasks, go = await start(prepare(dev_ai_consent="1")); go(2); self.assertIn("Настроить", texts(FT.FilledButton))
            for t in tasks: t.cancel()
        asyncio.run(run())

    def test_onboarding_with_sex_creates_women_plan(self):
        async def run():
            d = tempfile.mkdtemp(); os.environ["FLET_APP_STORAGE_DATA"] = d
            st = Storage(os.path.join(d, "habits.db")); st.set_setting("lang", "ru"); st.close()
            page, tasks, go = await start(d)
            self.assertIn("Женщина", texts(FT.OutlinedButton))                         # выбор пола на первом экране
            field = next(c for c in FT.TextField.call_args_list if c.kwargs.get("label", "").startswith("Ваш возраст"))
            field.kwargs["on_change"](types.SimpleNamespace(control=types.SimpleNamespace(value="30")))
            pick = next(c for c in FT.OutlinedButton.call_args_list if c.kwargs.get("content") == "Женщина")
            FT.FilledButton.reset_mock(); pick.kwargs["on_click"](MagicMock())          # перерисовка с выбранной «Женщина»
            self.assertIn("Женщина", texts(FT.FilledButton))
            nxt = next(c for c in FT.FilledButton.call_args_list if c.kwargs.get("content") == "Далее")
            FT.Text.reset_mock(); FT.FilledButton.reset_mock(); nxt.kwargs["on_click"](MagicMock())
            st = Storage(os.path.join(d, "habits.db")); self.assertEqual((st.get_setting("age"), st.get_setting("sex")), ("30", "f")); st.close()
            shown = " ".join(str(c.args[0]) for c in FT.Text.call_args_list if c.args)
            self.assertIn("• Вода: 1600 мл", shown); self.assertIn("женщина", shown)       # план для женщины: вода по EFSA
            for t in tasks: t.cancel()
        asyncio.run(run())

    def test_onboarding_rejects_bad_age_even_with_sex(self):
        async def run():
            d = tempfile.mkdtemp(); os.environ["FLET_APP_STORAGE_DATA"] = d
            st = Storage(os.path.join(d, "habits.db")); st.set_setting("lang", "ru"); st.close()
            page, tasks, go = await start(d)
            field = next(c for c in FT.TextField.call_args_list if c.kwargs.get("label", "").startswith("Ваш возраст"))
            field.kwargs["on_change"](types.SimpleNamespace(control=types.SimpleNamespace(value="7")))
            nxt = next(c for c in FT.FilledButton.call_args_list if c.kwargs.get("content") == "Далее"); nxt.kwargs["on_click"](MagicMock())
            st = Storage(os.path.join(d, "habits.db")); self.assertIsNone(st.get_setting("age")); st.close()
            for t in tasks: t.cancel()
        asyncio.run(run())

    # ---------- язык интерфейса ----------
    def all_strings(self):
        """Все строки, переданные в любые конструкторы Flet (то, что увидит пользователь)."""
        out = []
        def walk(v):
            if isinstance(v, str): out.append(v)
            elif isinstance(v, (list, tuple)): [walk(i) for i in v]
            elif isinstance(v, dict): [walk(i) for i in v.values()]
        for c in FT.mock_calls:
            walk(list(c.args)); walk(c.kwargs)
        return out

    def test_first_run_shows_language_choice_with_three_languages(self):
        async def run():
            d = tempfile.mkdtemp(); os.environ["FLET_APP_STORAGE_DATA"] = d           # язык ещё не выбран
            page, tasks, go = await start(d)
            self.assertEqual(sorted(texts(FT.FilledButton)), sorted(["Русский", "Қазақша", "English"]))
            for t in tasks: t.cancel()
        asyncio.run(run())

    def test_choose_english_then_everything_is_english(self):
        async def run():
            d = tempfile.mkdtemp(); os.environ["FLET_APP_STORAGE_DATA"] = d
            page, tasks, go = await start(d)
            btn = next(c for c in FT.FilledButton.call_args_list if c.kwargs.get("content") == "English")
            FT.reset_mock(); btn.kwargs["on_click"](MagicMock())
            shown = self.all_strings()
            self.assertIn("Welcome!", shown); self.assertIn("Woman", shown); self.assertIn("Prefer not to say", shown)
            st = Storage(os.path.join(d, "habits.db")); self.assertEqual(st.get_setting("lang"), "en"); st.close()
            for t in tasks: t.cancel()
        asyncio.run(run())

    def test_english_ui_has_no_russian_on_any_tab(self):
        async def run():
            d = prepare(dev_ai_consent="1", secret_ai_key="k", dev_weather_consent="1"); st = Storage(os.path.join(d, "habits.db"))
            st.set_setting("lang", "en"); st.set_setting("sex", "f"); st.set_setting("plan", "Balanced · age 52"); st.close()
            real = weather.fetch_weather; weather.fetch_weather = lambda lat, lon: BAD
            try:
                page, tasks, go = await start(d)
                for i in (0, 1, 2, 3, 4): go(i)
                nav = [c.kwargs.get("label") for c in FT.NavigationBarDestination.call_args_list][-5:]
                self.assertEqual(nav, ["Today", "Walk", "Assistant", "Medications", "Profile"])
                cyr = sorted({s for s in self.all_strings() if CYR.search(s) and s not in ALLOWED_MIXED})
                self.assertEqual(cyr, [], "русский текст в английском интерфейсе")
                for t in tasks: t.cancel()
            finally: weather.fetch_weather = real
        asyncio.run(run())

    def _click(self, mock, label):
        c = next(c for c in mock.call_args_list if c.kwargs.get("content") == label)
        c.kwargs["on_click"](MagicMock())

    def test_english_deep_screens_have_no_russian(self):
        """Экраны глубже вкладок: цели, отчёт, тренировка, режим болезни, выбор плана, чат с предложениями."""
        def fake(url, headers, body, timeout):
            blocks = [{"type": "text", "text": "Here is a plan"},
                      {"type": "tool_use", "id": "t1", "name": "propose_training_plan",
                       "input": {"title": "My plan", "goals": [{"name": "Steps", "target": 6000, "unit": "steps"}]}},
                      {"type": "tool_use", "id": "t2", "name": "propose_home_workout",
                       "input": {"title": "Home 12 min", "rounds": 2, "exercises": [{"name": "Squats", "seconds": 60, "reps": 12}]}}]
            return 200, json.dumps({"content": blocks}).encode()
        async def run():
            d = prepare(dev_ai_consent="1", secret_ai_key="k", dev_weather_consent="1")
            st = Storage(os.path.join(d, "habits.db")); st.set_setting("lang", "en"); st.set_setting("sex", "m"); st.set_setting("plan", "Balanced")
            st.add_medication("Aspirin", "100 mg", "08:00", 127); st.close()
            real = weather.fetch_weather; weather.fetch_weather = lambda lat, lon: BAD
            try:
                page, tasks, go = await start(d, fake)
                go(0)
                self._click(FT.FilledButton, "🏠 Home workout")            # экран тренировки
                self._click(FT.OutlinedButton, "Light")
                self._click(FT.TextButton, "← Back")
                self._click(FT.OutlinedButton, "Report"); self._click(FT.TextButton, "← Back")      # недельный отчёт
                self._click(FT.OutlinedButton, "Goals"); self._click(FT.TextButton, "← Back")       # цели
                self._click(FT.OutlinedButton, "🤒 I'm ill")                                         # режим болезни
                yes = [c for c in FT.FilledButton.call_args_list if c.kwargs.get("content") == "Turn on"][-1]; yes.kwargs["on_click"](MagicMock())
                go(0); self._click(FT.OutlinedButton, "Recovery stretching")                         # растяжка при болезни
                self._click(FT.TextButton, "← Back")
                go(2)                                                                              # чат
                chip = next(c for c in FT.OutlinedButton.call_args_list if str(c.kwargs.get("content", "")).startswith("The weather is bad"))
                n = len(tasks); chip.kwargs["on_click"](MagicMock()); await asyncio.gather(*tasks[n:]); go(2)
                go(3); go(4)
                self._click(FT.OutlinedButton, "Change plan")                                        # выбор плана
                cyr = sorted({s for s in self.all_strings() if CYR.search(s) and s not in ALLOWED_MIXED and "Aspirin" not in s})
                self.assertEqual(cyr, [], "русский текст в английском интерфейсе")
                for t in tasks: t.cancel()
            finally: weather.fetch_weather = real
        asyncio.run(run())

    def test_kazakh_ui_tabs_and_profile_language_switch(self):
        async def run():
            d = prepare(); st = Storage(os.path.join(d, "habits.db")); st.set_setting("lang", "ru"); st.close()
            page, tasks, go = await start(d); go(4)
            kk = next(c for c in FT.OutlinedButton.call_args_list if c.kwargs.get("content") == "Қазақша")
            FT.reset_mock(); kk.kwargs["on_click"](MagicMock())
            labels = [c.kwargs.get("label") for c in FT.NavigationBarDestination.call_args_list][-5:]
            self.assertEqual(labels, ["Бүгін", "Серуен", "Көмекші", "Дәрілер", "Профиль"])
            st = Storage(os.path.join(d, "habits.db")); self.assertEqual(st.get_setting("lang"), "kk"); st.close()
            go(0); self.assertTrue(any("Жоспар:" in s for s in self.all_strings()))
            for t in tasks: t.cancel()
        asyncio.run(run())

    def test_language_persists_across_restart(self):
        async def run():
            d = prepare(); st = Storage(os.path.join(d, "habits.db")); st.set_setting("lang", "en"); st.close()
            page, tasks, go = await start(d); go(0)
            self.assertIn("Today", self.all_strings()); self.assertEqual(i18n.get_language(), "en")
            for t in tasks: t.cancel()
        asyncio.run(run())

    def test_goal_created_in_english_is_found_after_switching_language(self):
        async def run():
            d = prepare(); st = Storage(os.path.join(d, "habits.db")); st.set_setting("lang", "en"); st.close()
            i18n.set_language("en")
            st = Storage(os.path.join(d, "habits.db")); st.add_goal(i18n.tr("Домашняя тренировка"), 15, i18n.tr("мин"), date.today()); st.close()
            i18n.set_language("kk")
            self.assertIn("Home workout".casefold(), {v.casefold() for v in i18n.variants("Домашняя тренировка")})
        asyncio.run(run())

    def test_minor_needs_parental_confirmation(self):
        async def run():
            d = prepare(); st = Storage(os.path.join(d, "habits.db")); st.set_setting("age", "14"); st.close()
            page, tasks, go = await start(d); go(2)
            self.assertIn("Родители разрешили", texts(FT.FilledButton)); self.assertNotIn("Согласен(на)", texts(FT.FilledButton))
            for t in tasks: t.cancel()
        asyncio.run(run())

    def test_chat_proposal_flow_with_fake_ai(self):
        sent = []
        def fake(url, headers, body, timeout):
            sent.append(json.loads(body))
            blocks = [{"type": "text", "text": "Вот домашняя тренировка"},
                      {"type": "tool_use", "id": "t1", "name": "propose_home_workout",
                       "input": {"title": "Дома 12 минут", "rounds": 2, "exercises": [{"name": "Приседания", "seconds": 60, "reps": 12}]}}]
            return 200, json.dumps({"content": blocks}).encode()
        async def run():
            page, tasks, go = await start(prepare(dev_ai_consent="1", secret_ai_key="k"), fake); go(2)
            chip = next(c for c in FT.OutlinedButton.call_args_list if c.kwargs.get("content", "").startswith("Погода плохая"))
            n = len(tasks); chip.kwargs["on_click"](MagicMock())
            await asyncio.gather(*tasks[n:]); FT.FilledButton.reset_mock(); FT.Text.reset_mock(); go(2)
            self.assertIn("Открыть", texts(FT.FilledButton))
            self.assertEqual(len(sent), 1); self.assertIn("Возраст: 52", json.dumps(sent[0], ensure_ascii=False))
            for t in tasks: t.cancel()
        asyncio.run(run())

    def test_medical_message_blocked_without_network(self):
        def fake(*a): raise AssertionError("ИИ не должен вызываться при опасных симптомах")
        async def run():
            page, tasks, go = await start(prepare(dev_ai_consent="1", secret_ai_key="k"), fake); go(2)
            chips = [c for c in FT.OutlinedButton.call_args_list if c.kwargs.get("content", "")]
            # собственное сообщение: найдём поле ввода и вызовем on_submit с опасным текстом
            field = FT.TextField.return_value; field.value = "Болит в груди, трудно дышать"
            on_submit = next(c.kwargs["on_submit"] for c in FT.TextField.call_args_list if c.kwargs.get("on_submit"))
            n = len(tasks); on_submit(MagicMock()); await asyncio.gather(*tasks[n:])
            FT.Text.reset_mock(); go(2)
            shown = " ".join(str(c.args[0]) for c in FT.Text.call_args_list if c.args)
            self.assertIn("112", shown)                      # фиксированный ответ приложения показан в чате
            self.assertIn("прекратите нагрузку", shown)
            for t in tasks: t.cancel()
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
