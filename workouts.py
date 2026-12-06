"""Домашние тренировки и растяжка (детерминированно, без ИИ) + проверка любых предложенных планов.

Те же проверки применяются к тому, что предложит ИИ: нельзя «до отказа», нельзя прыжки пожилым и больным,
длительности ограничены. Это ориентиры общего характера, не медицинские назначения.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from .logic import ValidationError
from .plans import parse_age, parse_sex
from .i18n import N_, tr

MAX_EXERCISES = 15
MAX_REPS = 100
MAX_EXERCISE_SECONDS = 600
MAX_WORKOUT_MINUTES = 60
MAX_SICK_MINUTES = 15
MAX_TITLE = 60
MAX_PLAN_AHEAD_DAYS = 30
LEVELS = ("light", "balance", "active")
TOMORROW_WORDS = ("завтра", "ертең", "tomorrow")
TODAY_WORDS = ("сегодня", "бүгін", "today")
_BANNED_ALWAYS = ("до отказа", "через боль", "терпи", "натощак", "без воды", "пока не упад", "задержк дыхани", "задержать дыхани",
                  "to failure", "until failure", "through the pain", "push through", "on an empty stomach", "hold your breath",
                  "шаршағанша", "ауырсынуға қарамай", "аш қарынға", "тынысты ұстап")
_BANNED_SENIOR_SICK = ("прыж", "бег", "спринт", "берпи", "тяжел", "штанг", "интервал", "пресс до",
                       "jump", "run", "sprint", "burpee", "heavy", "barbell", "interval",
                       "секір", "жүгір", "жүгіру", "ауыр салмақ", "штанга")
_BANNED_SICK = ("гантел", "отжиман", "планк", "выпад", "присед", "кардио", "hiit",
                "dumbbell", "push-up", "pushup", "plank", "lunge", "squat", "cardio",
                "гантель", "итерілу", "отырып-тұру", "кардио")


@dataclass(frozen=True)
class Exercise:
    name: str
    seconds: int                 # время на упражнение вместе с отдыхом
    reps: Optional[int] = None
    note: str = ""


@dataclass(frozen=True)
class Workout:
    id: str
    title: str
    kind: str                    # home | stretch
    rounds: int
    warmup: Optional[Exercise]
    circuit: tuple
    cooldown: Optional[Exercise]
    warnings: tuple = ()

    @property
    def seconds(self) -> int:
        extra = sum(e.seconds for e in (self.warmup, self.cooldown) if e)
        return extra + self.rounds * sum(e.seconds for e in self.circuit)

    @property
    def minutes(self) -> int:
        return max(1, math.ceil(self.seconds / 60))


@dataclass(frozen=True)
class PlannedSession:
    id: int
    kind: str                    # stretch | home
    title: str
    when: datetime
    done: bool = False


def _group(age: int) -> str:
    return "junior" if age <= 17 else "senior" if age >= 65 else "adult"


def _reps(base: int, k: float, lo: int = 3) -> int:
    return max(lo, min(MAX_REPS, round(base * k)))


def _rep_ex(name, base, k, note="", lo=3):
    r = _reps(base, k, lo)
    return Exercise(name, r * 3 + 20, r, note)


def _hold_ex(name, base_sec, k, note=""):
    s = max(10, int(round(base_sec * k / 5) * 5))
    return Exercise(name, s + 15, None, tr('удерживайте {0} с. {1}', s, note).strip())


GENERAL_WARNINGS = (N_('Остановитесь при боли, головокружении или одышке. Дышите ровно, не задерживайте дыхание.'),
                    N_('Это общие ориентиры и не заменяют совет врача.'))


def general_warnings() -> tuple:
    return tuple(tr(w) for w in GENERAL_WARNINGS)


def home_workout(age, level: str = "balance", sex=None) -> Workout:
    """Круговая тренировка дома без инвентаря по возрасту и уровню. Пол меняет подбор упражнений
    (акцент на ноги/ягодицы/корпус или на руки/грудь); нагрузка по времени и повторениям одинакова."""
    age = parse_age(age)
    sex = parse_sex(sex)
    if level not in LEVELS:
        raise ValidationError("Неизвестный уровень нагрузки")
    g = _group(age)
    k = {"light": 0.6, "balance": 1.0, "active": 1.3}[level]
    if g == "senior":
        k = min(k, 1.0)
    if g == "junior":
        if sex == "f":
            circuit = [_rep_ex(tr('Приседания'), 12, k), _rep_ex(tr('Ягодичный мостик'), 12, k),
                       _rep_ex(tr('Отжимания (от пола или от колен)'), 8, k), _rep_ex(tr('Выпады на месте'), 10, k),
                       _hold_ex(tr('Боковая планка'), 15, k, tr('на каждую сторону')), _rep_ex(tr('Скручивания лёжа'), 12, k)]
        elif sex == "m":
            circuit = [_rep_ex(tr('Приседания'), 12, k), _rep_ex(tr('Отжимания (от пола или от колен)'), 10, k),
                       _rep_ex(tr('Выпады на месте'), 10, k), _hold_ex(tr('Планка'), 20, k),
                       _rep_ex(tr('Скручивания лёжа'), 12, k)]
        else:
            circuit = [_rep_ex(tr('Приседания'), 12, k), _rep_ex(tr('Отжимания (от пола или от колен)'), 8, k),
                       _rep_ex(tr('Выпады на месте'), 10, k), _hold_ex(tr('Планка'), 20, k),
                       _rep_ex(tr('Скручивания лёжа'), 12, k)]
        if level != "light":
            circuit.insert(3, _rep_ex(tr('Прыжки «звёздочка»'), 15, k))
        warm = Exercise(tr('Разминка: ходьба на месте и махи руками'), 120)
        cool = Exercise(tr('Растяжка основных мышц'), 120)
    elif g == "adult":
        if sex == "f":
            circuit = [_rep_ex(tr('Приседания'), 15, k), _rep_ex(tr('Ягодичный мостик'), 15, k),
                       _rep_ex(tr('Отжимания (от пола или от колен)'), 8, k), _rep_ex(tr('Выпады на месте'), 10, k),
                       _hold_ex(tr('Боковая планка'), 20, k, tr('на каждую сторону')), _rep_ex(tr('Подъём ног лёжа'), 12, k)]
        elif sex == "m":
            circuit = [_rep_ex(tr('Приседания'), 15, k), _rep_ex(tr('Отжимания (от пола или от колен)'), 12, k),
                       _rep_ex(tr('Выпады на месте'), 10, k), _hold_ex(tr('Планка'), 30, k),
                       _rep_ex(tr('Скручивания лёжа'), 15, k)]
        else:
            circuit = [_rep_ex(tr('Приседания'), 15, k), _rep_ex(tr('Ягодичный мостик'), 12, k),
                       _rep_ex(tr('Отжимания (от пола или от колен)'), 10, k), _rep_ex(tr('Выпады на месте'), 10, k),
                       _hold_ex(tr('Планка'), 30, k)]
        if level == "active":
            circuit.append(_hold_ex(tr('Скалолаз (медленно)'), 20, 1.0))
        warm = Exercise(tr('Разминка: суставная гимнастика и ходьба на месте'), 180)
        cool = Exercise(tr('Растяжка основных мышц'), 180)
    else:
        circuit = [_rep_ex(tr('Вставание со стула и присаживание'), 8, k, tr('стул у стены, без рывков')),
                   _rep_ex(tr('Подъёмы на носки, держась за опору'), 10, k),
                   _rep_ex(tr('Отжимания от стены'), 8, k), _hold_ex(tr('Стойка на одной ноге у опоры'), 15, k, tr('на каждую ногу')),
                   _rep_ex(tr('Подъём прямых рук вверх'), 10, k)]
        warm = Exercise(tr('Разминка: марш на месте, держась за опору'), 180)
        cool = Exercise(tr('Дыхание и лёгкая растяжка сидя'), 240)
    rounds = {"light": 1, "balance": 2, "active": 3 if g != "senior" else 2}[level]
    names = {"light": tr('Лёгкая'), "balance": tr('Базовая'), "active": tr('Активная')}
    warnings = general_warnings() + ((tr('Держитесь за опору, пол без скольжения.'),) if g == "senior" else ())
    if sex == "f" and age >= 18:
        warnings += (tr('При беременности и после родов тренируйтесь только по согласованию с врачом.'),)
    w = Workout(f"home-{age}{sex or ''}-{level}", tr('{0} домашняя тренировка · {1} лет', names[level], age), "home", rounds, warm,
                tuple(circuit), cool, warnings)
    validate_workout(w, age)
    return w


def stretch_session(age, sick: bool = False) -> Workout:
    """Мягкая растяжка. При болезни — только сидя/лёжа, короче, с дыханием; только когда уже самочувствие хорошее."""
    age = parse_age(age)
    t = 25 if sick else 35
    seated = sick or age >= 65
    ex = [Exercise(tr('Медленное дыхание: вдох 4 с, выдох 6 с'), 60, None, tr('сидя, плечи расслаблены')),
          Exercise(tr('Наклоны головы вправо и влево'), t * 2 // 1, None, tr('по 10–15 с в каждую сторону, мягко')),
          Exercise(tr('Круги плечами'), 30, None, tr('медленно, вперёд и назад')),
          Exercise(tr('Раскрытие груди: руки за спиной') if not seated else tr('Раскрытие груди сидя: руки в стороны'), t + 10),
          Exercise(tr('Боковые наклоны корпуса сидя') if seated else tr('Боковые наклоны стоя'), t * 2, None, tr('в каждую сторону'))]
    if not sick:
        ex.append(Exercise(tr('Растяжка задней поверхности бедра сидя'), t * 2, None, tr('на каждую ногу')))
    ex.append(Exercise(tr('Растяжка икр у стены') if not sick else tr('Повороты стоп и сгибание колен сидя'), t * 2, None,
                       tr('на каждую ногу')))
    ex.append(Exercise(tr('Спокойное дыхание и расслабление'), 60 if sick else 45))
    title = tr('Мягкая растяжка при выздоровлении · {0} лет', age) if sick else tr('Растяжка · {0} лет', age)
    w = Workout(f"stretch-{age}{'-sick' if sick else ''}", title, "stretch", 1, None, tuple(ex), None,
                general_warnings() + ((tr('Не растягивайтесь «до боли», не делайте резких движений.'),)
                                    + ((tr('Если снова поднялась температура или стало хуже — прекратите и отдохните.'),) if sick else ())))
    validate_workout(w, age, sick=sick)
    return w


def validate_workout(w: Workout, age, sick: bool = False) -> Workout:
    """Общая проверка для встроенных и предложенных ИИ тренировок."""
    age = parse_age(age)
    if w.kind not in ("home", "stretch") or not isinstance(w.title, str) or not w.title.strip() or len(w.title) > MAX_TITLE:
        raise ValidationError("Некорректное название тренировки")
    exercises = list(w.circuit) + [e for e in (w.warmup, w.cooldown) if e]
    if not w.circuit or len(w.circuit) > MAX_EXERCISES:
        raise ValidationError('В тренировке должно быть от 1 до {0} упражнений', MAX_EXERCISES)
    if not isinstance(w.rounds, int) or isinstance(w.rounds, bool) or not 1 <= w.rounds <= (2 if age >= 65 else 4):
        raise ValidationError("Некорректное число кругов")
    for e in exercises:
        if not isinstance(e.name, str) or not e.name.strip() or len(e.name) > MAX_TITLE or len(e.note or "") > 200:
            raise ValidationError("Некорректное название или заметка упражнения")
        if (isinstance(e.seconds, bool) or not isinstance(e.seconds, int) or not 5 <= e.seconds <= MAX_EXERCISE_SECONDS):
            raise ValidationError('Время упражнения «{0}» — от 5 до {1} с', e.name, MAX_EXERCISE_SECONDS)
        if e.reps is not None and (isinstance(e.reps, bool) or not isinstance(e.reps, int) or not 1 <= e.reps <= MAX_REPS):
            raise ValidationError('Число повторений «{0}» — от 1 до {1}', e.name, MAX_REPS)
        text = f"{e.name} {e.note}".lower()
        banned = list(_BANNED_ALWAYS)
        if age >= 65 or sick:
            banned += list(_BANNED_SENIOR_SICK)
        if sick:
            banned += list(_BANNED_SICK)
        for word in banned:
            if word in text:
                raise ValidationError('Упражнение «{0}» небезопасно для вашей ситуации', e.name)
    limit = MAX_SICK_MINUTES if sick else MAX_WORKOUT_MINUTES
    if w.minutes > limit:
        raise ValidationError(tr('Слишком долго: не больше {0} мин', limit) + (tr(' во время выздоровления') if sick else ""))
    return w


def describe(w: Workout) -> str:
    """Текст для экрана/озвучки."""
    def line(e: Exercise) -> str:
        part = tr('{0} раз', e.reps) if e.reps else tr('{0} с', e.seconds)
        return f"• {e.name} — {part}" + (f" ({e.note})" if e.note else "")
    lines = [tr('{0} · около {1} мин', w.title, w.minutes)]
    if w.warmup: lines.append(line(w.warmup))
    if w.rounds > 1: lines.append(tr('Повторите круг {0} раза:', w.rounds))
    lines += [line(e) for e in w.circuit]
    if w.cooldown: lines.append(line(w.cooldown))
    return "\n".join(lines)


# ---------- запланированные сеансы (например, растяжка в день, когда самочувствие хорошее) ----------
def validate_planned(kind, title, when, now: datetime) -> tuple:
    if kind not in ("stretch", "home"):
        raise ValidationError("Неизвестный вид занятия")
    title = " ".join(title.split()) if isinstance(title, str) else ""
    if not title or len(title) > MAX_TITLE:
        raise ValidationError("Название занятия — от 1 до 60 символов")
    if not isinstance(when, datetime):
        raise ValidationError("Время занятия указано неверно")
    if when < now - timedelta(minutes=1):
        raise ValidationError("Это время уже прошло")
    if when > now + timedelta(days=MAX_PLAN_AHEAD_DAYS):
        raise ValidationError('Можно планировать не дальше чем на {0} дней вперёд', MAX_PLAN_AHEAD_DAYS)
    return kind, title, when


def parse_when(text, now: datetime) -> datetime:
    """'2026-11-28 18:30' или '28.11 18:30' или 'завтра 18:30' -> datetime."""
    s = " ".join(str(text).strip().lower().split())
    try:
        for words, delta in ((TOMORROW_WORDS, 1), (TODAY_WORDS, 0)):
            for w in words:
                if s.startswith(w):
                    d = (now + timedelta(days=delta)).date()
                    return datetime.combine(d, datetime.strptime(s[len(w):].strip(), "%H:%M").time())
        for fmt in ("%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M"):
            try:
                return datetime.strptime(s, fmt)
            except ValueError:
                pass
        dt = datetime.strptime(s, "%d.%m %H:%M").replace(year=now.year)
        return dt if dt >= now - timedelta(days=1) else dt.replace(year=now.year + 1)
    except ValueError:
        raise ValidationError("Время: «завтра 18:30», «28.11 18:30» или «2026-11-28 18:30»") from None


def session_reminders(sessions, now: datetime) -> list:
    """[(notif_id, when, title, body)] для будущих невыполненных занятий."""
    out = []
    for s in sessions:
        if s.done or s.when <= now:
            continue
        body = (tr('Если самочувствие хорошее — самое время для мягкой растяжки. Если нет — отдыхайте.') if s.kind == "stretch"
                else tr('Время домашней тренировки. Если самочувствие плохое — пропустите.'))
        out.append((2_000_000 + s.id, s.when, s.title, body))
    return sorted(out, key=lambda r: r[1])
