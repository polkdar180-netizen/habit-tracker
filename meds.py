"""Напоминания о приёме лекарств: проверка данных и расчёт расписания (без UI и без Android).

Приложение НЕ подбирает лекарства и дозы — пользователь вводит то, что назначил врач.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from .logic import ValidationError
from .i18n import N_, tr

MAX_NAME_LEN = 60
MAX_DOSE_LEN = 40
MAX_TIMES = 8
ALL_DAYS = 0b1111111                      # бит 0 = понедельник … бит 6 = воскресенье
DAY_NAMES = [N_('Пн'), N_('Вт'), N_('Ср'), N_('Чт'), N_('Пт'), N_('Сб'), N_('Вс')]
MAX_SCHEDULED = 300                       # Android ограничивает число отложенных будильников
DEFAULT_HORIZON_DAYS = 14
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


@dataclass(frozen=True)
class Medication:
    id: int
    name: str
    dose: str
    times: tuple          # ("08:00", "20:30")
    days_mask: int
    active: bool = True


@dataclass(frozen=True)
class Reminder:
    notif_id: int
    when: datetime
    med_id: int
    name: str
    dose: str


def parse_time(value) -> str:
    """'8:5' -> ошибка, '8:05' -> '08:05'. Только ЧЧ:ММ, 00:00–23:59."""
    if not isinstance(value, str):
        raise ValidationError("Время указано неверно")
    m = _TIME_RE.match(value.strip().replace(".", ":"))
    if not m:
        raise ValidationError('Время «{0}» — используйте формат ЧЧ:ММ, например 08:30', value.strip())
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        raise ValidationError('Время «{0}» не существует', value.strip())
    return f"{h:02d}:{mi:02d}"


def parse_times(text) -> tuple:
    """'08:00, 14:00; 20:30' -> ('08:00', '14:00', '20:30'), отсортировано, без повторов."""
    if not isinstance(text, str) or not text.strip():
        raise ValidationError("Укажите хотя бы одно время приёма")
    parts = [p for p in re.split(r"[,;\s]+", text.strip()) if p]
    times = sorted({parse_time(p) for p in parts})
    if not times:
        raise ValidationError("Укажите хотя бы одно время приёма")
    if len(times) > MAX_TIMES:
        raise ValidationError('Не больше {0} приёмов в день', MAX_TIMES)
    return tuple(times)


def days_mask_from_list(days) -> int:
    """[0, 2, 4] -> маска; пустой/некорректный список — ошибка."""
    if not isinstance(days, (list, tuple, set)) or not days:
        raise ValidationError("Выберите хотя бы один день недели")
    mask = 0
    for d in days:
        if isinstance(d, bool) or not isinstance(d, int) or not 0 <= d <= 6:
            raise ValidationError("Некорректный день недели")
        mask |= 1 << d
    return mask


def validate_days_mask(mask) -> int:
    if isinstance(mask, bool) or not isinstance(mask, int) or not 1 <= mask <= ALL_DAYS:
        raise ValidationError("Выберите хотя бы один день недели")
    return mask


def validate_medication(name, dose, times, days_mask=ALL_DAYS) -> tuple:
    """-> (name, dose, times_tuple, days_mask). `times` — строка или список строк."""
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("Название лекарства не указано")
    name = " ".join(name.split())
    if len(name) > MAX_NAME_LEN:
        raise ValidationError('Название длиннее {0} символов', MAX_NAME_LEN)
    dose = " ".join(dose.split()) if isinstance(dose, str) else ""
    if len(dose) > MAX_DOSE_LEN:
        raise ValidationError('Дозировка длиннее {0} символов', MAX_DOSE_LEN)
    if isinstance(times, (list, tuple)):
        times = ", ".join(str(t) for t in times)
    return name, dose, parse_times(times), validate_days_mask(days_mask)


def days_label(mask: int) -> str:
    if mask == ALL_DAYS:
        return tr('каждый день')
    return ", ".join(tr(DAY_NAMES[i]) for i in range(7) if mask >> i & 1)


def next_occurrences(times, days_mask: int, now: datetime, horizon_days: int = DEFAULT_HORIZON_DAYS) -> list:
    """Ближайшие моменты приёма строго после `now` в пределах горизонта (по местному времени)."""
    out = []
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    for d in range(horizon_days + 1):
        day = start + timedelta(days=d)
        if not days_mask >> day.weekday() & 1:
            continue
        for t in times:
            h, m = int(t[:2]), int(t[3:])
            when = day.replace(hour=h, minute=m)
            if when > now:
                out.append(when)
    return out


def build_schedule(meds, now: datetime, horizon_days: int = DEFAULT_HORIZON_DAYS,
                   max_total: int = MAX_SCHEDULED) -> list:
    """Список напоминаний для всех активных лекарств, по времени. Ближайшие в приоритете при превышении лимита."""
    reminders = []
    for med in meds:
        if not med.active:
            continue
        for i, when in enumerate(next_occurrences(med.times, med.days_mask, now, horizon_days)):
            reminders.append(Reminder(1_000_000 + med.id * 10_000 + i, when, med.id, med.name, med.dose))
    reminders.sort(key=lambda r: (r.when, r.med_id))
    return reminders[:max_total]


def reminder_text(name: str, dose: str, hide_name: bool = False) -> tuple:
    """(заголовок, текст). При hide_name название не показывается на заблокированном экране."""
    if hide_name:
        return tr('Пора принять лекарство'), tr('Откройте приложение, чтобы посмотреть, какое именно.')
    return tr('Пора принять лекарство'), f"{name} {dose}".strip()


def schedule_end(reminders, horizon_days: int, now: datetime):
    """До какой даты гарантированно есть напоминания (последнее запланированное или конец горизонта)."""
    if not reminders:
        return None
    return min(reminders[-1].when, now + timedelta(days=horizon_days))
