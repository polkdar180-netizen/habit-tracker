"""Интерфейс на Flet (0.8x). Вся логика — в пакете habits, здесь только экраны и подключение датчиков.

ВАЖНО: файл написан по документации Flet (flet.dev/docs/services), но не запускался на устройстве
в среде разработки. При ошибках API сверяйтесь с документацией вашей версии Flet.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import os
import time
from datetime import date, datetime, timedelta

import flet as ft

from habits import ai, backup, geo, i18n, logic, meds as meds_mod, plans, safety, steps, weather, workouts
from habits.i18n import N_, localize as loc, tr
from habits.storage import Storage

try:
    import flet_geolocator as ftg      # геолокация — отдельный пакет
except ImportError:                     # без него приложение работает, но без GPS
    ftg = None
try:
    import flet.canvas as cv            # рисование маршрута
except Exception:
    cv = None
try:
    from flet_android_notifications import FletAndroidNotifications   # напоминания (только Android)
except ImportError:
    FletAndroidNotifications = None
try:
    from flet_stt import FletStt                      # распознавание речи (Android/iOS)
except ImportError:
    FletStt = None
try:
    from flet_tts import FletTts                      # озвучка ответов: своё расширение, см. native/README.md
except ImportError:
    FletTts = None
try:
    from flet_step_counter import StepCounterSensor   # аппаратный шагомер; своё расширение, см. native/README.md
except ImportError:
    StepCounterSensor = None

# Режим точности будильника для напоминаний. None = по умолчанию пакета (может опаздывать на минуты в режиме
# энергосбережения). Для точного времени укажите значение из таблицы schedule_mode в документации пакета.
REMINDER_SCHEDULE_MODE = None
PEDOMETER_POLL_SECONDS = 60

DAYS = [N_('Пн'), N_('Вт'), N_('Ср'), N_('Чт'), N_('Пт'), N_('Сб'), N_('Вс')]
RED, GREY = ft.Colors.RED, ft.Colors.GREY
BOLD = ft.FontWeight.BOLD
DISCLAIMER = (N_('Планы носят общий характер и не заменяют консультацию врача. При болезнях, травмах или плохом самочувствии посоветуйтесь с врачом.'))
MED_DISCLAIMER = (N_('Укажите лекарства и время приёма, которые назначил врач. Приложение не подбирает лекарства и дозы и не заменяет назначения врача.'))


def register_service(page, svc) -> None:
    """Сервисы Flet могут регистрироваться сами; добавляем только если ещё не добавлен."""
    try:
        if svc not in page.services:
            page.services.append(svc)
    except Exception:
        pass


async def maybe_await(value):
    return await value if inspect.isawaitable(value) else value


def app_dir() -> str:
    base = os.environ.get("FLET_APP_STORAGE_DATA") or os.path.join(os.path.expanduser("~"), ".habit_tracker")
    os.makedirs(base, exist_ok=True)
    return base


def safe_update(ctrl) -> None:
    """Элемент мог уйти с экрана (пользователь сменил вкладку) — тогда обновлять нечего."""
    try:
        ctrl.update()
    except Exception:
        pass


async def main(page: ft.Page):
    page.title = tr('Трекер активности')
    page.padding = 0
    page.theme = ft.Theme(color_scheme_seed=ft.Colors.TEAL)

    root = app_dir()
    store = Storage(os.path.join(root, "habits.db"))
    i18n.set_language(store.get_setting("lang"))
    backup_dir = os.path.join(root, "backups")
    state = {"tab": 0, "goal_id": None, "week": 0, "override": None, "hide_nav": False,
             "pedo_ok": None, "pedo_status": "", "rem_status": "", "rem_until": None,
             "loc": None, "weather": None, "weather_status": "", "hw": {"workout": None, "level": "balance", "sick": False},
             "chat": [], "proposals": [], "offer_sick": False, "busy": False, "listening": False,
             "assistant": None, "assistant_sig": None}
    body = ft.Container(expand=True, padding=16)

    # ---------- датчики ----------
    detector = steps.StepDetector()
    tracker = geo.RouteTracker()
    walk = {"active": False, "started": None, "gps": tr('GPS: не запущен'), "acc_error": None}
    ui = {}  # актуальные элементы экрана «Прогулка» (пересоздаются при каждой отрисовке)

    def on_accel(e):
        if not walk["active"]:
            return
        t = steps.normalize_timestamp(getattr(e, "timestamp", None), time.time())
        if detector.feed(t, e.x, e.y, e.z) and "steps" in ui:
            ui["steps"].value = str(detector.steps)
            safe_update(ui["steps"])

    def on_accel_error(e):
        walk["acc_error"] = str(getattr(e, "message", e))

    acc = ft.Accelerometer(on_reading=on_accel, on_error=on_accel_error,
                           interval=ft.Duration(milliseconds=50), enabled=False)
    register_service(page, acc)

    geo_service = None
    if ftg is not None:
        # Позиции запрашиваем сами раз в ~2 с (get_current_position): так проще контролировать расход батареи
        geo_service = ftg.Geolocator(
            configuration=ftg.GeolocatorConfiguration(accuracy=ftg.GeolocatorPositionAccuracy.HIGH))
        register_service(page, geo_service)

    notifier = FletAndroidNotifications() if FletAndroidNotifications is not None else None
    stt = FletStt() if FletStt is not None else None         # НЕ добавлять в page.overlay/controls
    tts = FletTts() if FletTts is not None else None
    pedo = None
    if StepCounterSensor is not None:
        pedo = StepCounterSensor()
        register_service(page, pedo)

    # ---------- общие помощники ----------
    def toast(msg: str):
        page.show_dialog(ft.SnackBar(ft.Text(msg)))

    def open_override(view, hide_nav=True):
        state["override"], state["hide_nav"] = view, hide_nav
        refresh()

    def close_override():
        state["override"] = None
        refresh()

    def voice_locale() -> str:
        return store.get_setting("dev_voice_locale") or i18n.STT_LOCALES[i18n.get_language()]

    def apply_language(lang: str):
        """Смена языка: сохраняется, обновляются названия, погода и напоминания."""
        i18n.set_language(lang)
        store.set_setting("lang", i18n.get_language())
        page.title = tr('Трекер активности')
        if state["weather"]:
            w, _a = state["weather"]
            state["weather"] = (w, weather.assess(w, int(store.get_setting("age", "30"))))
        page.run_task(reschedule_reminders)
        refresh()

    def language_view():
        return ft.Column(controls=[
            ft.Text("Тілді таңдаңыз · Выберите язык · Choose language", size=22, weight=BOLD),
            *[ft.FilledButton(content=name, on_click=lambda e, lg=lg: apply_language(lg)) for lg, name in i18n.NATIVE_NAMES.items()],
            ft.Text("Тілді кейін Профильден өзгертуге болады · Язык можно сменить позже в Профиле · "
                    "You can change the language later in Profile", size=12, color=GREY)], scroll=ft.ScrollMode.AUTO, expand=True)

    def refresh():
        age, plan = store.get_setting("age"), store.get_setting("plan")
        nav.destinations = nav_destinations()
        if store.get_setting("lang") is None:
            view, hide = language_view, True
        elif age is None:
            view, hide = onboarding_age_view, True
        elif plan is None:
            view, hide = plan_picker_view, True
        elif state["override"]:
            view, hide = state["override"], state["hide_nav"]
        else:
            view, hide = views[state["tab"]], False
        nav.visible = not hide
        body.content = view()
        page.update()

    def ask(title, fields, on_ok, ok_label=None, shown=()):
        ok_label = ok_label or tr('Сохранить')
        err = ft.Text("", color=RED)

        def submit(e):
            try:
                on_ok(*[f.value for f in fields])
            except (logic.ValidationError, backup.BackupError) as ex:
                err.value = str(ex)
                safe_update(err)
                return
            page.pop_dialog()
            refresh()

        page.show_dialog(ft.AlertDialog(
            modal=True, title=ft.Text(title),
            content=ft.Column(controls=[*fields, *shown, err], tight=True, scroll=ft.ScrollMode.AUTO),
            actions=[ft.TextButton(content=tr('Отмена'), on_click=lambda e: page.pop_dialog()),
                     ft.FilledButton(content=ok_label, on_click=submit)]))

    def confirm(title, text, on_yes, label=None):
        label = label or tr('Да')
        def do(e):
            page.pop_dialog()
            on_yes()
            refresh()
        page.show_dialog(ft.AlertDialog(
            modal=True, title=ft.Text(title), content=ft.Text(text),
            actions=[ft.TextButton(content=tr('Отмена'), on_click=lambda e: page.pop_dialog()),
                     ft.FilledButton(content=label, on_click=do)]))

    def h1(text):
        return ft.Text(text, size=24, weight=BOLD)

    # ---------- первый запуск: возраст -> план ----------
    def cur_sex():
        return plans.parse_sex(store.get_setting("sex"))

    def onboarding_age_view(edit=False):
        """Возраст и пол. edit=True — открыто из Профиля (можно вернуться назад)."""
        if "onb_sex" not in state:
            state["onb_sex"] = store.get_setting("sex", "n") if edit else "n"
            state["onb_age_text"] = store.get_setting("age", "") if edit else ""
        age = ft.TextField(label=tr('Ваш возраст (10–80 лет)'), keyboard_type=ft.KeyboardType.NUMBER, value=state["onb_age_text"],
                           on_change=lambda e: state.update(onb_age_text=e.control.value))
        err = ft.Text("", color=RED)

        def pick_sex(v):
            state["onb_sex"] = v
            refresh()

        def go(e):
            try:
                a = plans.parse_age(state["onb_age_text"])
            except logic.ValidationError as ex:
                err.value = str(ex)
                safe_update(err)
                return
            set_age(a, state["onb_sex"])
            state.pop("onb_sex", None)
            if edit:
                state["override"], state["hide_nav"] = plan_picker_view, True
            refresh()

        labels = [("f", tr('Женщина')), ("m", tr('Мужчина')), ("n", tr('Не указывать'))]
        chips = ft.Row(controls=[(ft.FilledButton if state["onb_sex"] == k else ft.OutlinedButton)(
            content=v, on_click=lambda e, k=k: pick_sex(k)) for k, v in labels], wrap=True)

        def back(e):
            state.pop("onb_sex", None)
            close_override()

        return ft.Column(controls=[
            *([ft.TextButton(content=tr('← Назад'), on_click=back)] if edit else []),
            h1(tr('Изменить возраст и пол') if edit else tr('Добро пожаловать!')),
            ft.Text(tr('Укажите возраст и пол — мы предложим подходящий день тренировки. Данные хранятся только на вашем телефоне.')),
            age, ft.Text(tr('Пол'), weight=BOLD), chips,
            ft.Text(tr('Пол влияет на норму воды (по данным EFSA), длину шага и подбор домашних упражнений. Шаги и минуты активности у мужчин и женщин одинаковы (рекомендации ВОЗ). Можно не указывать — тогда берутся средние значения.'), size=11, color=GREY),
            err,
            ft.FilledButton(content=tr('Далее'), on_click=go),
        ], scroll=ft.ScrollMode.AUTO, expand=True)

    def set_age(a: int, sex: str = "n"):
        store.set_setting("age", str(a))
        store.set_setting("sex", plans.parse_sex(sex) or "n")

    def apply_plan(title, items):
        created, updated = store.apply_plan(items, date.today())
        store.set_setting("plan", title)
        state["override"] = None
        state["tab"] = 0
        toast(tr('План «{0}»: добавлено целей {1}, обновлено {2}', title, created, updated))
        refresh()

    def custom_plan_dialog(e=None):
        title = ft.TextField(label=tr('Название плана (необязательно)'))
        text = ft.TextField(label=tr('Цели: «Название; норма; единица»'), multiline=True, min_lines=4, max_lines=8,
                            hint_text=tr('Ходьба; 7000; шагов\nОтжимания; 20; раз'))

        def ok(t, body_text):
            apply_plan(plans.validate_plan_title(t), plans.parse_custom_plan(body_text))

        ask(tr('Мой день тренировки'), [title, text, ft.Text(tr('Каждая цель — с новой строки.'), size=12, color=GREY)],
            ok, tr('Применить'))

    def plan_picker_view():
        age = int(store.get_setting("age"))
        cards = []
        for p in plans.plans_for_age(age, cur_sex()):
            lines = "\n".join(f"• {i.name}: {i.target:g} {i.unit}" for i in p.items)
            cards.append(ft.Card(content=ft.Container(padding=12, content=ft.Column(controls=[
                ft.Text(p.title, size=18, weight=BOLD), ft.Text(p.description, size=12, color=GREY), ft.Text(lines),
                ft.FilledButton(content=tr('Выбрать'), on_click=lambda e, p=p: apply_plan(p.title, p.items))]))))

        def change_age(e):
            state.pop("onb_sex", None)
            store.delete_setting("age")
            state["override"] = None
            refresh()

        controls = [h1(tr('Ваш день тренировки')),
                    ft.Text(tr('План рассчитан для возраста {0} лет. Выберите уровень нагрузки:', age)),
                    *cards,
                    ft.OutlinedButton(content=tr('Написать свой день тренировки'), icon=ft.Icons.EDIT, on_click=custom_plan_dialog),
                    ft.TextButton(content=tr('Изменить возраст'), on_click=change_age),
                    ft.Text(tr(DISCLAIMER), size=11, color=GREY)]
        if store.get_setting("plan") is not None:        # открыт из профиля — можно вернуться
            controls.insert(1, ft.TextButton(content=tr('← Назад'), on_click=lambda e: close_override()))
        return ft.Column(controls=controls, scroll=ft.ScrollMode.AUTO, expand=True)

    # ---------- окошко воды ----------
    def water_card(goal, today):
        totals = store.totals_for_goal(goal.id)
        drunk = totals.get(today, 0.0)
        pct = logic.progress_percent(drunk, goal.daily_target)
        streak = logic.current_streak(totals, goal.daily_target, today, store.effective_rest_days(today))
        rec = plans.water_ml_for_age(store.get_setting("age"), cur_sex())

        def add(ml):
            try:
                store.add_water(goal.id, ml, today, today)
            except logic.ValidationError as ex:
                toast(str(ex))
                return
            refresh()

        def custom(e):
            val = ft.TextField(label=tr('Сколько выпито, мл'), keyboard_type=ft.KeyboardType.NUMBER, autofocus=True)
            ask(tr('Добавить воду'), [val], lambda v: store.add_water(goal.id, v, today, today), tr('Добавить'))

        def undo(e):
            toast(tr('Последняя запись отменена') if store.undo_last_water(goal.id, today) else tr('Нечего отменять'))
            refresh()

        def edit_norm(e):
            val = ft.TextField(label=tr('Норма в день, мл'), value=f"{goal.daily_target:g}",
                               keyboard_type=ft.KeyboardType.NUMBER)
            ask(tr('Норма воды'), [val, ft.Text(tr('Рекомендуемая для вашего возраста: {0} мл', rec), size=12, color=GREY)],
                lambda v: store.set_goal_target(goal.id, plans.validate_water_target(v)))

        quick = [ft.FilledTonalButton(content=f"+{ml}", on_click=lambda e, ml=ml: add(ml)) for ml in (150, 250, 500)]
        return ft.Card(content=ft.Container(padding=12, content=ft.Column(controls=[
            ft.Row(controls=[ft.Text(tr('💧 Вода'), size=18, weight=BOLD, expand=True), ft.Text(f"🔥 {streak}", size=16)]),
            ft.ProgressBar(value=min(1, drunk / goal.daily_target)),
            ft.Text(tr('{0:g} / {1:g} мл  ({2}%)', drunk, goal.daily_target, pct)),
            ft.Row(controls=[*quick, ft.OutlinedButton(content=tr('Свой объём'), on_click=custom)], wrap=True),
            ft.Row(controls=[ft.TextButton(content=tr('↩ Отменить последнее'), on_click=undo),
                             ft.TextButton(content=tr('Норма'), on_click=edit_norm)], wrap=True),
            ft.Text(tr(plans.WATER_NOTE), size=10, color=GREY)])))

    def water_enable_card(today):
        rec = plans.water_ml_for_age(store.get_setting("age"), cur_sex())

        def enable(e):
            store.add_goal(tr(plans.WATER_NAME), rec, tr(plans.WATER_UNIT), today)
            refresh()

        return ft.Card(content=ft.Container(padding=12, content=ft.Column(controls=[
            ft.Text(tr('💧 Вода'), size=18, weight=BOLD),
            ft.Text(tr('Рекомендуемая норма для вашего возраста: {0} мл в день.', rec)),
            ft.FilledButton(content=tr('Следить за водой'), on_click=enable),
            ft.Text(tr(plans.WATER_NOTE), size=10, color=GREY)])))

    # ---------- вкладка 1: Сегодня ----------
    def add_log_dialog(g):
        val = ft.TextField(label=tr('Сколько ({0})', loc(g.unit)), keyboard_type=ft.KeyboardType.NUMBER, autofocus=True)
        ask(tr('Запись: {0}', loc(g.name)), [val], lambda v: store.add_log(g.id, v, date.today(), date.today()), tr('Добавить'))

    def today_view():
        all_goals, today = store.list_goals(), date.today()
        water = logic.find_water_goal(all_goals)
        goals = [g for g in all_goals if water is None or g.id != water.id]
        if not all_goals:
            return ft.Column(controls=[h1(tr('Сегодня')), ft.Text(tr('Пока нет целей.'), size=16),
                                        ft.FilledButton(content=tr('Цели'), icon=ft.Icons.FLAG, on_click=lambda e: open_override(goals_view, False))])
        cards = []
        for g in goals:
            totals = store.totals_for_goal(g.id)
            t = totals.get(today, 0.0)
            streak = logic.current_streak(totals, g.daily_target, today, store.effective_rest_days(today))
            pct = logic.progress_percent(t, g.daily_target)
            cards.append(ft.Card(content=ft.Container(padding=12, content=ft.Column(controls=[
                ft.Row(controls=[ft.Text(loc(g.name), size=18, weight=BOLD, expand=True), ft.Text(f"🔥 {streak}", size=16)]),
                ft.ProgressBar(value=pct / 100),
                ft.Row(controls=[ft.Text(f"{t:g} / {g.daily_target:g} {loc(g.unit)}  ({pct}%)", expand=True),
                                 ft.FilledTonalButton(content=tr('+ Добавить'), on_click=lambda e, g=g: add_log_dialog(g))]),
            ]))))
        plan = store.get_setting("plan", "")
        status = state["pedo_status"] or (tr('Шаги за весь день: нужен модуль аппаратного шагомера (см. native/README.md). Пока шаги считаются только во время «Прогулки».') if pedo is None else "")
        return ft.Column(controls=[
            ft.Row(controls=[ft.Container(content=h1(tr('Сегодня')), expand=True),
                             ft.OutlinedButton(content=tr('Отчёт'), icon=ft.Icons.BAR_CHART, on_click=lambda e: open_override(report_view, False)),
                             ft.OutlinedButton(content=tr('Цели'), icon=ft.Icons.FLAG, on_click=lambda e: open_override(goals_view, False))], wrap=True),
            ft.Text(tr('План: {0}', plan), size=12, color=GREY), ft.Text(status, size=11, color=GREY),
            sick_card(), weather_card(),
            water_card(water, today) if water else water_enable_card(today), *cards],
                         scroll=ft.ScrollMode.AUTO, expand=True)

    # ---------- вкладка 2: Прогулка (шаги + GPS) ----------
    def tick_ui():
        if "time" not in ui:
            return
        elapsed = (datetime.now() - walk["started"]).total_seconds() if walk["started"] else 0
        ui["time"].value = geo.format_duration(elapsed)
        ui["dist"].value = geo.format_distance(tracker.distance_m)
        ui["gps"].value = walk["gps"]
        for k in ("time", "dist", "gps"):
            safe_update(ui[k])

    async def timer_loop():
        while walk["active"]:
            tick_ui()
            await asyncio.sleep(1)

    async def gps_loop():
        while walk["active"]:
            try:
                p = await geo_service.get_current_position()
                acc_m = getattr(p, "accuracy", 0.0) or 0.0
                res = tracker.add(p.latitude, p.longitude, time.time(), acc_m)
                walk["gps"] = (tr('GPS: точность ±{0:.0f} м', acc_m) if res in ("accepted", "jitter")
                               else tr('GPS: сигнал слабый (±{0:.0f} м)', acc_m) if res == "accuracy" else tr('GPS: ищу сигнал…'))
            except Exception:
                walk["gps"] = tr('GPS: нет сигнала')
            await asyncio.sleep(2)

    async def start_walk(e):
        if walk["active"]:
            return
        detector.reset()
        tracker.reset()
        walk.update(active=True, started=datetime.now(), acc_error=None, gps=tr('GPS: запрашиваю разрешение…'))
        acc.enabled = True
        safe_update(acc)
        use_gps = False
        if geo_service is None:
            walk["gps"] = tr('GPS: пакет flet-geolocator не установлен')
        else:
            try:
                status = str(await geo_service.request_permission()).upper()
                use_gps = "DENIED" not in status
                walk["gps"] = tr('GPS: ищу сигнал…') if use_gps else tr('GPS: доступ запрещён — считаю только шаги')
            except Exception as ex:
                walk["gps"] = tr('GPS недоступен: {0}', ex)
        asyncio.create_task(timer_loop())
        if use_gps:
            asyncio.create_task(gps_loop())
        refresh()

    async def stop_walk(e):
        if not walk["active"]:
            return
        walk["active"] = False
        acc.enabled = False
        safe_update(acc)
        ended = datetime.now()
        elapsed = (ended - walk["started"]).total_seconds()
        summary = geo.summarize_walk(detector.steps, tracker, plans.stride_length_m(store.get_setting("age"), cur_sex()), elapsed)
        if summary.steps < 5 and summary.distance_m < 20:
            toast(tr('Слишком короткая прогулка — не сохранена'))
        else:
            goal = logic.find_steps_goal(store.list_goals())
            try:
                store.save_walk(walk["started"], ended, summary.steps, summary.distance_m, elapsed,
                                summary.source, tracker.points, goal.id if (goal and pedo is None) else None)
                note = tr(' (по расстоянию GPS)') if summary.source == "gps_estimate" else ""
                toast(tr('Сохранено: {0} шагов{1}, {2}', summary.steps, note, geo.format_distance(summary.distance_m)))
            except logic.ValidationError as ex:
                toast(tr('Не удалось сохранить: {0}', ex))
        walk["started"] = None
        refresh()

    def route_preview(points, w=280, h=220):
        coords = [(p["lat"], p["lon"]) for p in points]
        if len(coords) < 2:
            return ft.Text(tr('Маршрут не записан (мало точек GPS)'), color=GREY)
        info = ft.Text(tr('Старт: {0:.5f}, {1:.5f}\nФиниш: {2:.5f}, {3:.5f}', coords[0][0], coords[0][1], coords[-1][0], coords[-1][1]), size=11, color=GREY)
        if cv is None:
            return info
        try:
            xy = geo.project_route(coords, w, h)
            path = cv.Path(elements=[cv.Path.MoveTo(*xy[0])] + [cv.Path.LineTo(x, y) for x, y in xy[1:]],
                           paint=ft.Paint(color=ft.Colors.TEAL, stroke_width=3, style=ft.PaintingStyle.STROKE))
            shapes = [path, cv.Circle(xy[0][0], xy[0][1], 6, ft.Paint(color=ft.Colors.GREEN)),
                      cv.Circle(xy[-1][0], xy[-1][1], 6, ft.Paint(color=ft.Colors.RED))]
            return ft.Column(controls=[
                ft.Container(width=w, height=h, bgcolor=ft.Colors.TEAL_50, content=cv.Canvas(shapes=shapes)),
                ft.Text(tr('● старт  ● финиш (север сверху)'), size=11, color=GREY), info], tight=True)
        except Exception:
            return info

    def show_walk(w):
        pts = store.get_walk_points(w["id"])
        src = {"sensor": tr('датчик'), "gps_estimate": tr('оценка по GPS'), "none": "—"}[w["source"]]

        def delete(e):
            page.pop_dialog()
            confirm(tr('Удалить прогулку?'), tr('Маршрут будет удалён. Записанные шаги в целях останутся.'),
                    lambda: store.delete_walk(w["id"]), tr('Удалить'))

        page.show_dialog(ft.AlertDialog(
            title=ft.Text(f"{w['started_at']:%d.%m.%Y %H:%M}"),
            content=ft.Column(controls=[
                ft.Text(tr('Шаги: {0} ({1})\nРасстояние: {2}\nВремя: {3}', w['steps'], src, geo.format_distance(w['distance_m']), geo.format_duration(w['duration_s']))),
                route_preview(pts)], tight=True, scroll=ft.ScrollMode.AUTO),
            actions=[ft.TextButton(content=tr('Удалить'), on_click=delete),
                     ft.FilledButton(content=tr('Закрыть'), on_click=lambda e: page.pop_dialog())]))

    def walk_view():
        ui.clear()
        if walk["active"]:
            ui["steps"] = ft.Text(str(detector.steps), size=72, weight=BOLD)
            ui["dist"] = ft.Text(geo.format_distance(tracker.distance_m), size=20)
            ui["time"] = ft.Text("00:00", size=20)
            ui["gps"] = ft.Text(walk["gps"], size=12, color=GREY)
            return ft.Column(controls=[
                h1(tr('Идёт прогулка')),
                ft.Row(controls=[ui["steps"]], alignment=ft.MainAxisAlignment.CENTER),
                ft.Text(tr('шагов'), text_align=ft.TextAlign.CENTER),
                ft.Row(controls=[ui["dist"], ui["time"]], alignment=ft.MainAxisAlignment.SPACE_AROUND),
                ui["gps"],
                ft.Text(walk["acc_error"] or tr('Держите экран включённым: шаги считаются, пока приложение открыто.'),
                        size=12, color=RED if walk["acc_error"] else GREY),
                ft.FilledButton(content=tr('Завершить'), icon=ft.Icons.STOP, on_click=stop_walk)],
                scroll=ft.ScrollMode.AUTO, expand=True)
        rows = [ft.ListTile(title=ft.Text(tr('{0:%d.%m %H:%M} · {1} шагов', w['started_at'], w['steps'])),
                            subtitle=ft.Text(f"{geo.format_distance(w['distance_m'])} · {geo.format_duration(w['duration_s'])}"),
                            on_click=lambda e, w=w: show_walk(w)) for w in store.list_walks(15)]
        return ft.Column(controls=[
            h1(tr('Прогулка')),
            ft.Text(tr('Шаги считаются по датчику движения, маршрут — по GPS. Данные остаются на телефоне.'), size=12, color=GREY),
            ft.FilledButton(content=tr('Начать прогулку'), icon=ft.Icons.DIRECTIONS_WALK, on_click=start_walk),
            ft.Divider(), ft.Text(tr('История'), weight=BOLD), *(rows or [ft.Text(tr('Прогулок пока нет'), color=GREY)])],
            scroll=ft.ScrollMode.AUTO, expand=True)

    # ---------- вкладка 3: Недельный отчёт ----------
    def report_view():
        goals, today = store.list_goals(), date.today()
        if not goals:
            return ft.Text(tr('Нет целей для отчёта.'), size=16)
        if state["goal_id"] not in [g.id for g in goals]:
            state["goal_id"] = goals[0].id
        g = next(x for x in goals if x.id == state["goal_id"])
        totals = store.totals_for_goal(g.id)
        r = logic.weekly_report(totals, g.daily_target, today + timedelta(weeks=state["week"]), today, store.effective_rest_days(today))

        def pick(gid):
            state["goal_id"] = gid
            refresh()

        def shift(n):
            state["week"] = min(0, state["week"] + n)
            refresh()

        chips = [(ft.FilledButton if x.id == g.id else ft.OutlinedButton)(
            content=loc(x.name), on_click=lambda e, gid=x.id: pick(gid)) for x in goals]
        chg = "—" if r.change_percent is None else f"{r.change_percent:+g}%"
        day_rows = [ft.Row(controls=[
            ft.Text(tr(DAYS[i]), width=30),
            ft.ProgressBar(value=0 if x.in_future else min(1, x.value / g.daily_target), expand=True),
            ft.Text("✓" if x.met else ("·" if x.in_future else ("🛌" if x.rest and x.value == 0 else f"{x.value:g}")), width=56)]) for i, x in enumerate(r.days)]
        return ft.Column(controls=[
            ft.TextButton(content=tr('← Назад'), on_click=lambda e: close_override()),
            h1(tr('Недельный отчёт')), ft.Row(controls=chips, wrap=True),
            ft.Row(controls=[ft.IconButton(icon=ft.Icons.CHEVRON_LEFT, on_click=lambda e: shift(-1)),
                             ft.Text(f"{r.week_start:%d.%m} – {r.week_start + timedelta(days=6):%d.%m.%Y}", expand=True,
                                     text_align=ft.TextAlign.CENTER),
                             ft.IconButton(icon=ft.Icons.CHEVRON_RIGHT, on_click=lambda e: shift(1))]),
            *day_rows, ft.Divider(),
            ft.Text(tr('Выполнено дней: {0} из {1} ({2}%)', r.days_met, r.days_counted, r.completion_percent)),
            ft.Text(tr('Всего: {0:g} {1}, в среднем {2:.1f} в день', r.total, loc(g.unit), r.average_per_day)),
            ft.Text(tr('Лучший день: {0}', tr(DAYS[r.best_day.weekday()]) if r.best_day else '—')),
            ft.Text(tr('К прошлой неделе: {0}', chg)),
            ft.Text(tr('Лучшая серия за всё время: {0} дн.', logic.longest_streak(totals, g.daily_target, store.effective_rest_days(today))))],
            scroll=ft.ScrollMode.AUTO, expand=True)

    # ---------- вкладка 4: Цели ----------
    def add_goal_dialog(e=None):
        name = ft.TextField(label=tr('Название (например, Ходьба)'))
        target = ft.TextField(label=tr('Дневная норма'), keyboard_type=ft.KeyboardType.NUMBER)
        unit = ft.TextField(label=tr('Единица (шагов, мин, км)'))
        ask(tr('Новая цель'), [name, target, unit], lambda n, t, u: store.add_goal(n, t, u, date.today()))

    def goals_view():
        rows = [ft.ListTile(title=ft.Text(loc(g.name)), subtitle=ft.Text(tr('{0:g} {1} в день', g.daily_target, loc(g.unit))),
                            trailing=ft.IconButton(icon=ft.Icons.DELETE, on_click=lambda e, g=g: confirm(
                                tr('Удалить цель?'), tr('«{0}» и вся история будут удалены безвозвратно.', loc(g.name)),
                                lambda: store.delete_goal(g.id), tr('Удалить')))) for g in store.list_goals()]
        return ft.Column(controls=[
            ft.TextButton(content=tr('← Назад'), on_click=lambda e: close_override()),
            ft.Row(controls=[ft.Container(content=h1(tr('Цели')), expand=True),
                             ft.FilledButton(content=tr('Добавить'), icon=ft.Icons.ADD, on_click=add_goal_dialog)]),
            *(rows or [ft.Text(tr('Список пуст'))])], scroll=ft.ScrollMode.AUTO, expand=True)

    # ---------- вкладка 5: Профиль и копии ----------
    def change_profile(e=None):
        state.pop("onb_sex", None)
        open_override(lambda: onboarding_age_view(edit=True))

    def make_backup(e):
        try:
            toast(tr('Копия создана: {0}', os.path.basename(backup.write_backup_file(store, backup_dir))))
            refresh()
        except backup.BackupError as ex:
            toast(str(ex))

    def restore(path):
        def do():
            try:
                backup.restore_backup(store, path, backup_dir)
                toast(tr('Данные восстановлены'))
            except backup.BackupError as ex:
                toast(tr('Ошибка: {0}', ex))

        confirm(tr('Восстановить данные?'), tr('Текущие данные будут заменены. Перед этим создаётся страховочная копия.'),
                do, tr('Восстановить'))

    def profile_view():
        files = backup.list_backups(backup_dir)[:8]
        file_rows = [ft.ListTile(title=ft.Text(os.path.basename(p), size=13), leading=ft.Icon(ft.Icons.RESTORE),
                                 on_click=lambda e, p=p: restore(p)) for p in files]

        def open_picker(e):
            open_override(plan_picker_view)

        return ft.Column(controls=[
            h1(tr('Профиль')),
            ft.Text(tr('Возраст: {0} лет · пол: ', store.get_setting('age')) + {"f": tr('женщина'), "m": tr('мужчина')}.get(store.get_setting("sex"), tr('не указан'))),
            ft.Text(tr('План: {0}', store.get_setting('plan', '—'))),
            ft.Text("Язык · Тіл · Language", weight=BOLD),
            ft.Row(controls=[(ft.FilledButton if i18n.get_language() == lg else ft.OutlinedButton)(
                content=name, on_click=lambda e, lg=lg: apply_language(lg)) for lg, name in i18n.NATIVE_NAMES.items()], wrap=True),
            ft.Row(controls=[ft.OutlinedButton(content=tr('Сменить план'), on_click=open_picker),
                             ft.OutlinedButton(content=tr('Изменить возраст и пол'), on_click=change_profile)], wrap=True),
            ft.Divider(), ft.Text(tr('Помощник и погода'), size=18, weight=BOLD),
            ft.Switch(label=tr('Предупреждения о погоде'), value=weather_enabled(), on_change=lambda e: (
                enable_weather() if e.control.value else (store.delete_setting("dev_weather_consent"), state.update(weather=None, loc=None)), refresh())),
            *([ft.Switch(label=tr('Читать ответы помощника вслух'), value=store.get_setting("dev_voice_out") == "1",
                         on_change=lambda e: store.set_setting("dev_voice_out", "1" if e.control.value else "0"))] if tts is not None else []),
            ft.Row(controls=[ft.OutlinedButton(content=tr('Настройки помощника'), on_click=ai_settings_dialog),
                             ft.OutlinedButton(content=tr('Забыть ключ'), on_click=lambda e: (forget_ai_key(), toast(tr('Ключ удалён'))))], wrap=True),
            ft.Divider(), ft.Text(tr('Резервные копии'), size=18, weight=BOLD),
            ft.FilledButton(content=tr('Создать копию'), icon=ft.Icons.BACKUP, on_click=make_backup),
            ft.Text(tr('Нажмите на копию, чтобы восстановить:'), size=12, color=GREY),
            *(file_rows or [ft.Text(tr('Копий пока нет'), color=GREY)]),
            ft.Text(tr('Папка копий: {0}', backup_dir), size=11, color=GREY, selectable=True),
            ft.Divider(), ft.Text(tr(DISCLAIMER), size=11, color=GREY)], scroll=ft.ScrollMode.AUTO, expand=True)

    # ---------- вкладка 4: Лекарства (напоминания) ----------
    async def reschedule_reminders(e=None):
        """Пересоздаёт все напоминания на ближайшие 14 дней. Вызывается при запуске и при любом изменении."""
        if notifier is None:
            state["rem_status"] = tr('Напоминания работают только в Android-приложении (пакет flet-android-notifications).')
            return
        now = datetime.now()
        sched = meds_mod.build_schedule(store.list_medications(), now)
        hide = store.get_setting("hide_med_names") == "1"
        extra = {} if REMINDER_SCHEDULE_MODE is None else {"schedule_mode": REMINDER_SCHEDULE_MODE}
        try:
            await maybe_await(notifier.cancel_all())
            for r in sched:
                title, text = meds_mod.reminder_text(r.name, r.dose, hide)
                await maybe_await(notifier.schedule_notification(
                    notification_id=r.notif_id, title=title, body=text, scheduled_time=r.when,
                    payload=f"med:{r.med_id}", **extra))
            for nid, when, title, body in workouts.session_reminders(store.list_planned_sessions(), now):
                await maybe_await(notifier.schedule_notification(
                    notification_id=nid, title=title, body=body, scheduled_time=when, payload=f"session:{nid}", **extra))
            end = meds_mod.schedule_end(sched, meds_mod.DEFAULT_HORIZON_DAYS, now)
            state["rem_status"] = (tr('Активных лекарств нет.') if not sched else
                                   tr('Запланировано напоминаний: {0} (до {1:%d.%m %H:%M}). Список обновляется при каждом открытии приложения — открывайте его хотя бы раз в 2 недели.', len(sched), end))
        except Exception as ex:
            state["rem_status"] = tr('Не удалось запланировать напоминания: {0}', ex)
        if state["tab"] == 3 and not state["override"]:
            refresh()

    async def allow_notifications(e):
        if notifier is None:
            toast(tr('Напоминания работают только в Android-приложении'))
            return
        try:
            ok = await maybe_await(notifier.request_permissions())
            toast(tr('Уведомления разрешены') if ok else tr('Уведомления запрещены — напоминания не придут'))
            if ok:
                await reschedule_reminders()
        except Exception as ex:
            toast(tr('Ошибка: {0}', ex))

    def med_dialog(med=None):
        mask = med.days_mask if med else meds_mod.ALL_DAYS
        name = ft.TextField(label=tr('Название лекарства'), value=med.name if med else "")
        dose = ft.TextField(label=tr('Дозировка (1 таблетка, 100 мг…)'), value=med.dose if med else "")
        times = ft.TextField(label=tr('Время приёма: 08:00, 14:00, 21:30'), value=", ".join(med.times) if med else "")
        days = [ft.Checkbox(label=d, value=bool(mask >> i & 1)) for i, d in enumerate(meds_mod.DAY_NAMES)]

        def ok(n, d, t):
            m = meds_mod.days_mask_from_list([i for i, c in enumerate(days) if c.value])
            if med:
                store.update_medication(med.id, n, d, t, m)
            else:
                store.add_medication(n, d, t, m)
            page.run_task(reschedule_reminders)

        ask(tr('Изменить лекарство') if med else tr('Новое лекарство'), [name, dose, times], ok,
            shown=[ft.Text(tr('Дни приёма:'), size=12, color=GREY), ft.Row(controls=days, wrap=True, spacing=0)])

    def toggle_med(m, value):
        store.set_medication_active(m.id, value)
        page.run_task(reschedule_reminders)
        refresh()

    def set_hide_names(value):
        store.set_setting("hide_med_names", "1" if value else "0")
        page.run_task(reschedule_reminders)

    def delete_med(m):
        def do():
            store.delete_medication(m.id)
            page.run_task(reschedule_reminders)

        confirm(tr('Удалить лекарство?'), tr('«{0}» и его напоминания будут удалены.', m.name), do, tr('Удалить'))

    def meds_view():
        cards = []
        for m in store.list_medications():
            cards.append(ft.Card(content=ft.Container(padding=12, content=ft.Column(controls=[
                ft.Row(controls=[ft.Text(f"{m.name} {m.dose}".strip(), size=17, weight=BOLD, expand=True),
                                 ft.Switch(value=m.active, on_change=lambda e, m=m: toggle_med(m, e.control.value))]),
                ft.Text("⏰ " + ", ".join(m.times) + " · " + meds_mod.days_label(m.days_mask)),
                ft.Row(controls=[ft.TextButton(content=tr('Изменить'), icon=ft.Icons.EDIT, on_click=lambda e, m=m: med_dialog(m)),
                                 ft.TextButton(content=tr('Удалить'), icon=ft.Icons.DELETE, on_click=lambda e, m=m: delete_med(m))])]))))
        return ft.Column(controls=[
            ft.Row(controls=[ft.Container(content=h1(tr('Лекарства')), expand=True),
                             ft.FilledButton(content=tr('Добавить'), icon=ft.Icons.ADD, on_click=lambda e: med_dialog())]),
            ft.Text(tr(MED_DISCLAIMER), size=11, color=GREY),
            ft.Text(state["rem_status"] or tr('Напоминания ещё не планировались.'), size=12),
            ft.Row(controls=[ft.OutlinedButton(content=tr('Разрешить уведомления'), on_click=allow_notifications),
                             ft.OutlinedButton(content=tr('Обновить напоминания'), on_click=reschedule_reminders)], wrap=True),
            ft.Switch(label=tr('Скрывать название лекарства в уведомлении'), value=store.get_setting("hide_med_names") == "1",
                      on_change=lambda e: set_hide_names(e.control.value)),
            *(cards or [ft.Text(tr('Лекарств пока нет'), color=GREY)])], scroll=ft.ScrollMode.AUTO, expand=True)

    # ---------- шаги за весь день: аппаратный шагомер ----------
    async def sync_steps():
        """Читает накопительный счётчик шагов телефона и переводит разницу в шаги по дням."""
        if pedo is None:
            return
        try:
            if not state["pedo_ok"]:
                state["pedo_ok"] = bool(await pedo.request_permission())
            if not state["pedo_ok"]:
                state["pedo_status"] = tr('Нет разрешения «Физическая активность» — шаги за день не считаются.')
                return
            counter = int(await pedo.get_steps_since_boot())
            goal = logic.find_steps_goal(store.list_goals())
            store.record_pedometer_sample(counter, datetime.now(), goal.id if goal else None)
            state["pedo_status"] = tr('Шаги считаются весь день (аппаратный шагомер телефона).')
        except Exception as ex:
            state["pedo_status"] = tr('Шагомер недоступен: {0}', ex)

    async def pedometer_loop():
        while True:
            await sync_steps()
            if (store.get_setting("plan") is not None and not state["override"] and not walk["active"]
                    and state["tab"] in (0, 2)):
                refresh()
            await asyncio.sleep(PEDOMETER_POLL_SECONDS)

    # ---------- погода и предупреждения ----------
    def weather_enabled() -> bool:
        return store.get_setting("dev_weather_consent") == "1"

    async def refresh_weather(force: bool = False):
        if not weather_enabled() or geo_service is None:
            return
        try:
            if state["loc"] is None or force:
                status = str(await geo_service.request_permission()).upper()
                if "DENIED" in status:
                    state["weather_status"] = tr('Нет доступа к геолокации — погода недоступна.')
                    return
                pos = await geo_service.get_current_position()
                state["loc"] = (pos.latitude, pos.longitude)      # только в памяти, не сохраняется
            lat, lon = state["loc"]
            w = await asyncio.to_thread(weather.fetch_weather, lat, lon)
            state["weather"] = (w, weather.assess(w, int(store.get_setting("age", "30"))))
            state["weather_status"] = ""
        except weather.WeatherError as ex:
            state["weather_status"] = str(ex)
        except Exception as ex:
            state["weather_status"] = tr('Не удалось получить погоду: {0}', ex)
        if state["tab"] == 0 and not state["override"] and store.get_setting("plan") is not None:
            refresh()

    async def refresh_weather_forced():
        await refresh_weather(True)

    async def weather_loop():
        while True:
            await refresh_weather()
            await asyncio.sleep(1800)

    def enable_weather():
        store.set_setting("dev_weather_consent", "1")
        page.run_task(refresh_weather_forced)

    def weather_consent_dialog(e=None):
        confirm(tr('Предупреждения о погоде'),
                tr('Для прогноза приложение один раз определит ваше местоположение и отправит приблизительные координаты (до ~1 км) на сервис Open-Meteo.com. Больше ничего не отправляется. Выключить можно в Профиле.'),
                enable_weather, tr('Включить'))

    def weather_card():
        if not weather_enabled():
            return ft.Card(content=ft.Container(padding=12, content=ft.Column(controls=[
                ft.Text(tr('🌤 Предупреждения о погоде'), size=16, weight=BOLD),
                ft.Text(tr('Если на улице плохая погода, приложение предложит домашнюю тренировку.'), size=12),
                ft.FilledTonalButton(content=tr('Включить'), on_click=weather_consent_dialog)])))
        data = state["weather"]
        if data is None:
            return ft.Card(content=ft.Container(padding=12, content=ft.Row(controls=[
                ft.Text(state["weather_status"] or tr('Загружаю погоду…'), expand=True, size=12),
                ft.TextButton(content=tr('Обновить'), on_click=lambda e: page.run_task(refresh_weather_forced))])))
        w, a = data
        icon, color = {"good": ("☀️", ft.Colors.GREEN), "caution": ("⚠️", ft.Colors.ORANGE), "bad": ("⛔", RED)}[a.level]
        stale = "" if weather.is_fresh(w, datetime.now()) else tr(' (данные устарели)')
        controls = [ft.Text(f"{icon} {weather.summary(w, a)}{stale}", size=13, color=color),
                    ft.Text(a.advice, size=13)]
        if a.level != "good":
            controls.append(ft.FilledButton(content=tr('🏠 Домашняя тренировка'), on_click=lambda e: open_workout(None)))
        controls.append(ft.Text(tr(weather.ATTRIBUTION), size=9, color=GREY))
        return ft.Card(content=ft.Container(padding=12, content=ft.Column(controls=controls)))

    # ---------- домашняя тренировка / растяжка ----------
    def open_workout(workout, sick=False):
        state["hw"] = {"workout": workout, "level": "balance", "sick": sick}
        open_override(workout_view, True)

    def finish_workout(w):
        today = date.today()
        names = {"home": N_('Домашняя тренировка'), "stretch": N_('Растяжка')}
        known = {v.casefold() for v in i18n.variants(names[w.kind])}            # название могло быть создано на другом языке
        goal = next((g for g in store.list_goals() if g.name.casefold() in known), None)
        try:
            if goal is None and w.kind == "home":
                goal = store.get_goal(store.add_goal(tr(names["home"]), max(5, w.minutes), tr('мин'), today))
            if goal is not None:
                store.add_log(goal.id, w.minutes, today, today)
            toast(tr('Записано: {0} мин. Молодец!', w.minutes))
        except logic.ValidationError as ex:
            toast(str(ex))
        close_override()

    def plan_session_dialog(w):
        when = ft.TextField(label=tr('Когда напомнить'), value=tr('завтра 18:00'), hint_text=tr('завтра 18:00 · 28.11 09:30'))

        def ok(v):
            now = datetime.now()
            store.add_planned_session(w.kind, w.title, workouts.parse_when(v, now), now)
            page.run_task(reschedule_reminders)
            toast(tr('Занятие запланировано'))

        ask(tr('Запланировать занятие'), [when, ft.Text(tr('Придёт напоминание. Если самочувствие плохое — просто пропустите.'), size=12, color=GREY)], ok)

    def workout_view():
        hw = state["hw"]
        age = int(store.get_setting("age", "30"))
        w = hw["workout"] or workouts.home_workout(age, hw["level"], cur_sex())
        generated = hw["workout"] is None

        def set_level(lvl):
            hw["level"] = lvl
            refresh()

        chips = []
        if generated:
            labels = {"light": tr('Лёгкая'), "balance": tr('Базовая'), "active": tr('Активная')}
            chips = [ft.Row(controls=[(ft.FilledButton if hw["level"] == k else ft.OutlinedButton)(
                content=v, on_click=lambda e, k=k: set_level(k)) for k, v in labels.items()], wrap=True)]
        return ft.Column(controls=[
            ft.TextButton(content=tr('← Назад'), on_click=lambda e: close_override()),
            h1(w.title), *chips, ft.Text(workouts.describe(w), size=14),
            *[ft.Text(x, size=11, color=GREY) for x in w.warnings],
            ft.Row(controls=[ft.FilledButton(content=tr('Готово · {0} мин', w.minutes), icon=ft.Icons.CHECK,
                                             on_click=lambda e: finish_workout(w)),
                             ft.OutlinedButton(content=tr('Запланировать'), on_click=lambda e: plan_session_dialog(w))], wrap=True)],
            scroll=ft.ScrollMode.AUTO, expand=True)

    # ---------- режим болезни ----------
    def sick_card():
        today, since = date.today(), store.sick_since()
        if since is None:
            return ft.OutlinedButton(content=tr('🤒 Я болею'), on_click=lambda e: confirm(
                tr('Режим болезни'),
                tr('Дни болезни не будут обрывать серию и портить недельный отчёт. ') + tr(safety.SICK_GUIDANCE),
                lambda: store.start_sick(today), tr('Включить')))

        def recovered():
            n = store.end_sick(date.today())
            toast(tr('Выздоравливайте! Дней болезни учтено: {0}. Серия сохранена.', n))

        sessions = store.list_planned_sessions()
        rows = [ft.ListTile(title=ft.Text(s.title), subtitle=ft.Text(f"{s.when:%d.%m %H:%M}"), trailing=ft.Row(controls=[
            ft.IconButton(icon=ft.Icons.CHECK, on_click=lambda e, s=s: (store.mark_session_done(s.id), page.run_task(reschedule_reminders), refresh())),
            ft.IconButton(icon=ft.Icons.DELETE, on_click=lambda e, s=s: (store.delete_planned_session(s.id), page.run_task(reschedule_reminders), refresh()))],
            tight=True)) for s in sessions]
        age = int(store.get_setting("age", "30"))
        return ft.Card(content=ft.Container(padding=12, content=ft.Column(controls=[
            ft.Text(tr('🤒 Режим болезни с {0:%d.%m}', since), size=16, weight=BOLD),
            ft.Text(tr('Серия не прерывается. Отдыхайте.'), size=13), ft.Text(tr(safety.SICK_GUIDANCE), size=11, color=GREY),
            ft.Row(controls=[ft.FilledButton(content=tr('Мне лучше'), on_click=lambda e: confirm(tr('Выздоровели?'), tr('Дни болезни сохранятся как дни отдыха.'), recovered, tr('Да'))),
                             ft.OutlinedButton(content=tr('Растяжка для выздоровления'),
                                               on_click=lambda e: open_workout(workouts.stretch_session(age, sick=True), True))], wrap=True),
            *rows])))

    # ---------- помощник (ИИ, голос) ----------
    ui_chat = {}

    def get_assistant():
        key = store.get_setting("secret_ai_key", "")
        url, model = store.get_setting("dev_ai_url", ai.API_URL), store.get_setting("dev_ai_model", ai.DEFAULT_MODEL)
        if state["assistant_sig"] != (key, url, model):
            state["assistant"], state["assistant_sig"] = ai.Assistant(key, url, model), (key, url, model)
        return state["assistant"]

    async def speak(text: str):
        if tts is not None and store.get_setting("dev_voice_out") == "1":
            try:
                await maybe_await(tts.speak(text, voice_locale().replace("_", "-")))
            except Exception:
                pass

    async def send_message(text):
        text = (text or "").strip()
        if not text or state["busy"]:
            return
        state["chat"].append({"role": "user", "text": text})
        state["busy"] = True
        refresh()
        age, sick = int(store.get_setting("age", "30")), store.sick_since() is not None
        wtxt = None
        if weather_enabled() and state["weather"]:
            wtxt = weather.summary(*state["weather"])
        try:
            reply = await asyncio.to_thread(get_assistant().ask, text, age, ai.build_context(age, store.list_goals(), wtxt, sick), sick)
            state["chat"].append({"role": "assistant", "text": reply.text, "kind": reply.blocked or ""})
            state["chat"].extend({"role": "system", "text": tr('Предложение отклонено проверкой безопасности: ') + n} for n in reply.notes)
            state["proposals"].extend(reply.proposals)
            state["offer_sick"] = bool(not sick and safety.mentions_illness(text))
            await speak(reply.text)
        except (ai.AIError, logic.ValidationError) as ex:
            state["chat"].append({"role": "system", "text": str(ex)})
        except Exception as ex:
            state["chat"].append({"role": "system", "text": tr('Ошибка: {0}', ex)})
        state["busy"] = False
        refresh()

    def on_stt_result(e):
        try:
            d = json.loads(e.data)
        except (ValueError, TypeError):
            return
        text = d.get("text", "")
        if d.get("final"):
            state["listening"] = False

            async def go():
                await send_message(text)

            page.run_task(go)
        elif "input" in ui_chat:
            ui_chat["input"].value = text
            safe_update(ui_chat["input"])

    def on_stt_status(e):
        try:
            if json.loads(e.data).get("status") in ("notListening", "done"):
                state["listening"] = False
        except (ValueError, TypeError):
            pass

    def on_stt_error(e):
        state["listening"] = False
        toast(tr('Не удалось распознать речь'))

    if stt is not None:
        stt.on_result, stt.on_status, stt.on_error = on_stt_result, on_stt_status, on_stt_error

    async def start_listening():
        try:
            if not await stt.initialize():
                toast(tr('Нет доступа к микрофону'))
                return
            state["listening"] = True
            refresh()
            await stt.listen(locale_id=voice_locale(), listen_mode="dictation", pause_for_seconds=3)
        except Exception as ex:
            state["listening"] = False
            toast(tr('Голосовой ввод недоступен: {0}', ex))

    async def toggle_mic(e):
        if stt is None:
            toast(tr('Голосовой ввод: установите flet-stt (см. README)'))
            return
        if state["listening"]:
            await stt.stop()
            state["listening"] = False
            refresh()
        elif store.get_setting("dev_voice_consent") != "1":
            confirm(tr('Голосовой ввод'),
                    tr('Речь распознаёт сервис телефона (на Android — Google Speech Services). Запись может отправляться на сервер Google для распознавания. Продолжить?'),
                    lambda: (store.set_setting("dev_voice_consent", "1"), page.run_task(start_listening)), tr('Продолжить'))
        else:
            await start_listening()

    def ai_settings_dialog(e=None):
        key = ft.TextField(label=tr('Ключ доступа (или токен вашего прокси)'), password=True, can_reveal_password=True,
                           value=store.get_setting("secret_ai_key", ""))
        url = ft.TextField(label=tr('Адрес сервиса'), value=store.get_setting("dev_ai_url", ai.API_URL))
        model = ft.TextField(label=tr('Модель'), value=store.get_setting("dev_ai_model", ai.DEFAULT_MODEL))
        loc = ft.TextField(label=tr('Язык речи (ru_RU, kk_KZ, en_US)'), value=voice_locale())

        def ok(k, u, m, l):
            ai.Assistant(k, u.strip(), m.strip() or ai.DEFAULT_MODEL)          # проверка значений
            store.set_setting("secret_ai_key", k.strip())
            store.set_setting("dev_ai_url", u.strip())
            store.set_setting("dev_ai_model", m.strip() or ai.DEFAULT_MODEL)
            store.set_setting("dev_voice_locale", l.strip() or i18n.STT_LOCALES[i18n.get_language()])

        ask(tr('Настройки помощника'), [key, url, model, loc, ft.Text(
            tr('Для публикации приложения не держите ключ Anthropic в приложении: поднимите прокси (server/proxy.py) и укажите его адрес и токен. Ключ хранится на телефоне и не попадает в резервные копии.'), size=11, color=GREY)], ok)

    def forget_ai_key():
        store.delete_setting("secret_ai_key")
        state["assistant"], state["assistant_sig"] = None, None

    def proposal_card(p):
        def dismiss():
            if p in state["proposals"]:
                state["proposals"].remove(p)
            refresh()

        def apply_plan_p(e):
            if store.sick_since() is not None:
                toast(tr('Во время болезни планы нагрузки не применяются'))
                return
            if p in state["proposals"]:
                state["proposals"].remove(p)
            apply_plan(p.title, p.items)

        def schedule_p(e):
            try:
                now = datetime.now()
                store.add_planned_session("stretch", p.title, p.when, now)
                page.run_task(reschedule_reminders)
                toast(tr('Занятие запланировано'))
                dismiss()
            except logic.ValidationError as ex:
                toast(str(ex))

        if p.kind == "plan":
            body = "\n".join(f"• {i.name}: {i.target:g} {i.unit}" for i in p.items)
            primary = ft.FilledButton(content=tr('Применить'), on_click=apply_plan_p)
        else:
            body = workouts.describe(p.workout)
            if p.kind == "stretch_session" and p.when:
                primary = ft.FilledButton(content=tr('Запланировать на {0:%d.%m %H:%M}', p.when), on_click=schedule_p)
            else:
                primary = ft.FilledButton(content=tr('Открыть'), on_click=lambda e: open_workout(p.workout, store.sick_since() is not None))
        return ft.Card(content=ft.Container(padding=12, content=ft.Column(controls=[
            ft.Text(tr('💡 Предложение помощника: {0}', p.title), weight=BOLD), ft.Text(body, size=13),
            *([ft.Text(p.reason, size=11, color=GREY)] if p.reason else []),
            ft.Text(tr('Предложение проверено правилами безопасности. Решаете вы.'), size=10, color=GREY),
            ft.Row(controls=[primary, ft.TextButton(content=tr('Отклонить'), on_click=lambda e: dismiss())], wrap=True)])))

    def assistant_view():
        if store.get_setting("dev_ai_consent") != "1":
            def accept():
                store.set_setting("dev_ai_consent", "1")

            return ft.Column(controls=[
                h1(tr('Помощник')),
                ft.Text(tr('ИИ-помощник отвечает на вопросы о тренировках, предлагает планы, домашние тренировки и мягкую растяжку при болезни.')),
                ft.Text(tr('Что отправляется: ваши сообщения, возраст, названия и нормы целей, сводка погоды, признак болезни — на сервер ИИ (Anthropic, либо ваш прокси). Не отправляются: имя, координаты, лекарства, маршруты, история.'), size=12),
                ft.Text(tr('Не пишите имя, адрес и диагнозы. Помощник не врач и может ошибаться. При опасных симптомах ответ даёт приложение, без ИИ. Переписка не сохраняется.'), size=12),
                *([ft.Text(tr('Вам меньше 18 лет: пользоваться помощником можно только с разрешения родителей или опекунов. Попросите их прочитать это и подтвердить.'), size=12, color=RED)] if int(store.get_setting("age", "30")) < 18 else []),
                ft.FilledButton(content=tr('Родители разрешили') if int(store.get_setting("age", "30")) < 18 else tr('Согласен(на)'),
                                on_click=lambda e: (accept(), refresh()))], scroll=ft.ScrollMode.AUTO, expand=True)
        if not store.get_setting("secret_ai_key"):
            return ft.Column(controls=[h1(tr('Помощник')), ft.Text(tr('Помощник не настроен: укажите ключ доступа (или токен вашего прокси).')),
                                       ft.FilledButton(content=tr('Настроить'), on_click=ai_settings_dialog)], expand=True)
        bubbles = []
        for m in state["chat"][-30:]:
            mine = m["role"] == "user"
            color = ft.Colors.TEAL_100 if mine else (ft.Colors.RED_100 if m.get("kind") else (ft.Colors.ORANGE_100 if m["role"] == "system" else ft.Colors.GREY_200))
            bubbles.append(ft.Row(controls=[ft.Container(content=ft.Text(m["text"], size=14, color=ft.Colors.BLACK), bgcolor=color,
                                                         padding=10, border_radius=12, width=300)],
                                  alignment=ft.MainAxisAlignment.END if mine else ft.MainAxisAlignment.START))
        if not bubbles:
            bubbles.append(ft.Text(tr('Спросите про тренировки, погоду, растяжку. Например: «Погода плохая — что делать дома?»'), color=GREY, size=13))
        if state["busy"]:
            bubbles.append(ft.Text(tr('Помощник печатает…'), color=GREY, size=12))
        extras = [proposal_card(p) for p in state["proposals"]]
        if state["offer_sick"]:
            extras.append(ft.Card(content=ft.Container(padding=10, content=ft.Row(controls=[
                ft.Text(tr('Похоже, вы болеете. Включить режим болезни (серия не прервётся)?'), expand=True, size=12),
                ft.FilledButton(content=tr('Включить'), on_click=lambda e: (store.start_sick(date.today()), state.update(offer_sick=False), refresh()))]))))
        field = ft.TextField(hint_text=tr('Напишите или скажите…'), expand=True, on_submit=lambda e: page.run_task(send_text),
                             max_length=ai.MAX_USER_CHARS)
        ui_chat["input"] = field

        async def send_text():
            v = field.value
            field.value = ""
            await send_message(v)

        async def send_click(e):
            await send_text()

        def chip_sender(c):
            async def go():
                await send_message(c)
            return go

        chips = [tr('Погода плохая — что делать дома?'), tr('Составь план на неделю'), tr('Я заболел, что делать?')]
        return ft.Column(controls=[
            ft.Row(controls=[ft.Container(content=h1(tr('Помощник')), expand=True),
                             ft.IconButton(icon=ft.Icons.SETTINGS, on_click=ai_settings_dialog),
                             ft.IconButton(icon=ft.Icons.DELETE_SWEEP, on_click=lambda e: (state["chat"].clear(), state["proposals"].clear(),
                                                                                         state["assistant"] and state["assistant"].reset(), refresh()))]),
            ft.Column(controls=[*bubbles, *extras], scroll=ft.ScrollMode.AUTO, expand=True, spacing=8),
            ft.Row(controls=[ft.OutlinedButton(content=c, on_click=lambda e, c=c: page.run_task(chip_sender(c))) for c in chips], wrap=True),
            ft.Row(controls=[field,
                             ft.IconButton(icon=ft.Icons.MIC if not state["listening"] else ft.Icons.STOP, on_click=toggle_mic),
                             ft.IconButton(icon=ft.Icons.SEND, on_click=send_click)]),
            ft.Text(tr('ИИ может ошибаться и не заменяет врача.'), size=10, color=GREY)], expand=True)

    views = [today_view, walk_view, assistant_view, meds_view, profile_view]

    def on_nav(e):
        state["tab"] = int(e.control.selected_index)
        refresh()

    def nav_destinations():
        return [ft.NavigationBarDestination(icon=ft.Icons.TODAY, label=tr('Сегодня')),
                ft.NavigationBarDestination(icon=ft.Icons.DIRECTIONS_WALK, label=tr('Прогулка')),
                ft.NavigationBarDestination(icon=ft.Icons.CHAT, label=tr('Помощник')),
                ft.NavigationBarDestination(icon=ft.Icons.MEDICATION, label=tr('Лекарства')),
                ft.NavigationBarDestination(icon=ft.Icons.PERSON, label=tr('Профиль'))]

    nav = ft.NavigationBar(on_change=on_nav, destinations=nav_destinations())
    page.navigation_bar = nav
    page.add(ft.SafeArea(content=body, expand=True))
    refresh()
    page.run_task(reschedule_reminders)
    page.run_task(weather_loop)
    if pedo is not None:
        page.run_task(pedometer_loop)


if __name__ == "__main__":
    ft.run(main)
