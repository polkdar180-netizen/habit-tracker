"""Бизнес-логика трекера активности (без UI и без БД — только чистые функции).

Правила:
* цель = ежедневная норма (например, 30 минут или 8000 шагов);
* день «засчитан», если сумма записей за день >= нормы;
* серия = число засчитанных дней подряд. Серия НЕ обрывается, пока сегодняшний
  день не закончился: если сегодня норма ещё не выполнена, серия считается от вчера.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable, Mapping, Optional

from .i18n import LocalizedError, N_, tr

MAX_NAME_LEN = 40
MAX_UNIT_LEN = 15
MAX_VALUE = 100_000.0
MAX_BACKDAYS = 365
EPS = 1e-9


class ValidationError(LocalizedError, ValueError):
    """Некорректные пользовательские данные (текст переводится в момент показа)."""


@dataclass(frozen=True)
class Goal:
    id: int
    name: str
    daily_target: float
    unit: str
    created_on: date
    archived: bool = False


@dataclass(frozen=True)
class DayResult:
    day: date
    value: float
    met: bool
    in_future: bool
    rest: bool = False          # день болезни/отдыха: не считается ни выполненным, ни пропущенным


@dataclass(frozen=True)
class WeeklyReport:
    week_start: date
    days: list
    total: float
    days_met: int
    days_counted: int
    completion_percent: int
    average_per_day: float
    best_day: Optional[date]
    previous_total: float
    change_percent: Optional[float]


# ---------- валидация ----------
def _to_number(value, field: str) -> float:
    if isinstance(value, bool):
        raise ValidationError('{0}: ожидается число', field)
    if isinstance(value, str):
        value = value.strip().replace(",", ".")
        if not value:
            raise ValidationError('{0}: значение не указано', field)
    try:
        num = float(value)
    except (TypeError, ValueError):
        raise ValidationError('{0}: ожидается число', field) from None
    if not math.isfinite(num):
        raise ValidationError('{0}: недопустимое число', field)
    if num <= 0:
        raise ValidationError('{0}: должно быть больше нуля', field)
    if num > MAX_VALUE:
        raise ValidationError('{0}: не больше {1:g}', field, MAX_VALUE)
    return num


def validate_goal(name, target, unit):
    """Возвращает (name, target, unit) в нормализованном виде или бросает ValidationError."""
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("Название цели не указано")
    name = " ".join(name.split())
    if len(name) > MAX_NAME_LEN:
        raise ValidationError('Название длиннее {0} символов', MAX_NAME_LEN)
    if not isinstance(unit, str) or not unit.strip():
        raise ValidationError("Единица измерения не указана")
    unit = unit.strip()
    if len(unit) > MAX_UNIT_LEN:
        raise ValidationError('Единица длиннее {0} символов', MAX_UNIT_LEN)
    return name, _to_number(target, tr('Норма')), unit


def validate_log_value(value) -> float:
    return _to_number(value, tr('Значение'))


def validate_log_date(day, today: date) -> date:
    if not isinstance(day, date):
        raise ValidationError("Дата указана неверно")
    if day > today:
        raise ValidationError("Нельзя вносить записи в будущее")
    if (today - day).days > MAX_BACKDAYS:
        raise ValidationError('Нельзя вносить записи старше {0} дней', MAX_BACKDAYS)
    return day


# ---------- расчёты ----------
def sum_by_day(entries: Iterable) -> dict:
    """[(date, value), ...] -> {date: сумма}."""
    totals: dict = {}
    for day, value in entries:
        totals[day] = totals.get(day, 0.0) + float(value)
    return totals


def _check_target(target: float) -> None:
    if (isinstance(target, bool) or not isinstance(target, (int, float))
            or not math.isfinite(target) or target <= 0):
        raise ValidationError("Норма должна быть положительным числом")


def is_met(total: float, target: float) -> bool:
    _check_target(target)
    return total + EPS >= target


def progress_percent(total: float, target: float) -> int:
    """0..100; 100 только если норма реально выполнена."""
    if is_met(total, target):
        return 100
    return max(0, int(total / target * 100))


def current_streak(totals: Mapping, target: float, today: date, rest_days=()) -> int:
    """Серия дней подряд. Дни отдыха/болезни (rest_days) серию не обрывают и не увеличивают."""
    _check_target(target)
    rest = set(rest_days)
    floor = min([*totals.keys(), *rest, today])
    day = today if (today not in rest and is_met(totals.get(today, 0.0), target)) else today - timedelta(days=1)
    count = 0
    while day >= floor:
        if day in rest:
            day -= timedelta(days=1)
            continue
        if not is_met(totals.get(day, 0.0), target):
            break
        count += 1
        day -= timedelta(days=1)
    return count


def longest_streak(totals: Mapping, target: float, rest_days=()) -> int:
    _check_target(target)
    rest = set(rest_days)
    met_days = sorted(d for d, v in totals.items() if is_met(v, target) and d not in rest)
    best = run = 0
    prev = None
    for d in met_days:
        gap_is_rest = prev is not None and all(prev + timedelta(days=k) in rest for k in range(1, (d - prev).days))
        run = run + 1 if prev is not None and gap_is_rest else 1
        best = max(best, run)
        prev = d
    return best


def week_start(day: date) -> date:
    """Понедельник недели, в которую входит day."""
    return day - timedelta(days=day.weekday())


def weekly_report(totals: Mapping, target: float, any_day: date, today: date, rest_days=()) -> WeeklyReport:
    _check_target(target)
    rest = set(rest_days)
    start = week_start(any_day)
    days = []
    for i in range(7):
        d = start + timedelta(days=i)
        v = totals.get(d, 0.0)
        future = d > today
        is_rest = (d in rest) and not future
        days.append(DayResult(d, v, (not future) and not is_rest and is_met(v, target), future, is_rest))
    counted = [x for x in days if not x.in_future and not x.rest]      # дни болезни в «выполнено из» не входят
    total = sum(x.value for x in days if not x.in_future)
    met = sum(1 for x in counted if x.met)
    best = None
    seen = [x for x in days if not x.in_future]
    if seen:
        top = max(seen, key=lambda x: (x.value, -x.day.toordinal()))
        best = top.day if top.value > 0 else None
    prev_start = start - timedelta(days=7)
    prev_total = sum(totals.get(prev_start + timedelta(days=i), 0.0) for i in range(7))
    change = None if prev_total <= 0 else round((total - prev_total) / prev_total * 100, 1)
    return WeeklyReport(
        week_start=start, days=days, total=total, days_met=met,
        days_counted=len(counted),
        completion_percent=round(met / len(counted) * 100) if counted else 0,
        average_per_day=total / len(seen) if seen else 0.0,
        best_day=best, previous_total=prev_total, change_percent=change,
    )


STEP_UNITS = {"шагов", "шаги", "шаг", "steps", "step", "қадам", "қадамдар"}


def find_steps_goal(goals):
    """Цель, в которую автоматически идут шаги с датчика (единица «шагов»)."""
    for g in goals:
        if g.unit.casefold() in STEP_UNITS:
            return g
    return None


WATER_UNITS = {"мл", "ml"}
WATER_NAMES = {"вода", "су", "water"}


def find_water_goal(goals):
    """Цель «Вода»: по названию или единице «мл»."""
    for g in goals:
        if g.name.casefold() in WATER_NAMES or g.unit.casefold() in WATER_UNITS:
            return g
    return None


def validate_target(value) -> float:
    return _to_number(value, tr('Норма'))
