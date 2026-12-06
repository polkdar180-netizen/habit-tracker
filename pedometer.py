"""Учёт шагов за весь день по аппаратному счётчику шагов телефона (Android TYPE_STEP_COUNTER).

Аппаратный счётчик считает шаги сам — при выключенном экране и закрытом приложении. Это
накопительное число «с момента перезагрузки телефона». Приложению достаточно периодически
считывать его и превращать разницу в шаги по дням.

Допущения (честно): если между двумя считываниями прошла полночь, шаги делятся по дням
пропорционально времени; после перезагрузки телефона шаги между последним считыванием и
выключением теряются.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional

from .logic import ValidationError

MAX_STEPS_PER_DAY = 60_000      # выше — считаем сбоем датчика
MAX_COUNTER = 2**40


@dataclass(frozen=True)
class Sample:
    when: datetime              # местное время считывания (без часового пояса)
    counter: int                # шагов с момента перезагрузки


@dataclass
class LedgerUpdate:
    increments: dict = field(default_factory=dict)   # {date: шагов}
    accepted: bool = True
    reboot: bool = False
    clamped: bool = False
    reason: str = ""


def validate_sample(s: Sample) -> Sample:
    if not isinstance(s.when, datetime) or isinstance(s.counter, bool) or not isinstance(s.counter, int):
        raise ValidationError("Некорректное показание шагомера")
    if not 0 <= s.counter <= MAX_COUNTER:
        raise ValidationError("Некорректное показание шагомера")
    return s


def _split_by_days(start: datetime, end: datetime, total: int) -> dict:
    """Делит total по календарным дням пропорционально времени; сумма сохраняется точно."""
    if start.date() == end.date():
        return {start.date(): total}
    spans, cur = [], start
    while cur.date() < end.date():
        nxt = datetime.combine(cur.date() + timedelta(days=1), datetime.min.time())
        spans.append((cur.date(), (nxt - cur).total_seconds()))
        cur = nxt
    spans.append((end.date(), (end - cur).total_seconds()))
    whole = sum(s for _, s in spans)
    shares = [(d, total * s / whole) for d, s in spans]
    result = {d: int(v) for d, v in shares}
    left = total - sum(result.values())
    for d, v in sorted(shares, key=lambda x: x[1] - int(x[1]), reverse=True)[:left]:
        result[d] += 1
    return {d: n for d, n in result.items() if n > 0}


def apply_sample(prev: Optional[Sample], new: Sample) -> LedgerUpdate:
    """Новое считывание -> прирост шагов по дням. Первое считывание только запоминается."""
    validate_sample(new)
    if prev is None:
        return LedgerUpdate(reason="baseline")
    if new.when <= prev.when:
        return LedgerUpdate(accepted=False, reason="time_not_increasing")
    reboot = new.counter < prev.counter
    delta = new.counter if reboot else new.counter - prev.counter
    days_span = (new.when.date() - prev.when.date()).days + 1
    limit = MAX_STEPS_PER_DAY * days_span
    clamped = delta > limit
    delta = min(delta, limit)
    return LedgerUpdate(increments=_split_by_days(prev.when, new.when, delta) if delta else {},
                        reboot=reboot, clamped=clamped)
