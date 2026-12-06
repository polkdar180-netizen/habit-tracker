"""Индивидуальный «день тренировки» для каждого возраста (10–80 лет) и свой план пользователя.

Возрастных категорий нет: цифры плана вычисляются по возрасту плавной кривой, поэтому
у 52-летнего и 53-летнего планы разные. Это ориентиры общего характера, не медицинские назначения.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import logic
from .logic import ValidationError
from .i18n import N_, tr

MIN_AGE, MAX_AGE = 10, 80
MAX_PLAN_ITEMS = 8
MAX_PLAN_TITLE = 40
DEFAULT_CUSTOM_TITLE = N_('Мой план')

# Опорные точки «шагов в день» для уровня «Баланс»: (возраст, шагов); между ними — линейно
_STEPS_ANCHORS = ((10, 11000), (18, 10000), (45, 8000), (60, 7000), (80, 5000))
_STRIDE_ANCHORS = ((10, 0.60), (18, 0.75), (45, 0.75), (80, 0.62))   # длина шага, м (без учёта пола)
_STRIDE_SEX_FACTOR = {None: 1.0, "f": 0.933, "m": 1.04}              # с 14 лет: женщины в среднем ниже ростом
SEXES = ("f", "m")
# Питьё (≈80 % общего потребления воды), мл: (10–13 лет, с 14 лет). EFSA 2010: девочки 9–13 — 1,5 л, мальчики — 1,68 л;
# с 14 лет женщины 1,6 л, мужчины 2,0 л. Без указания пола берётся середина.
_WATER_BY_SEX = {None: (1600, 1800), "f": (1500, 1600), "m": (1700, 2000)}


# --- вода ---
WATER_NAME, WATER_UNIT = N_('Вода'), N_('мл')
MIN_WATER_TARGET, MAX_WATER_TARGET = 500, 6000
MAX_WATER_ADD = 3000          # за один раз
MAX_WATER_DAY = 6000          # за сутки — выше считаем опечаткой/опасным
WATER_NOTE = (N_('Объём питья (вода, чай, напитки; без воды из еды) по нормам EFSA для вашей возрастной группы при умеренной температуре и активности. В жару и при тренировках пейте больше. При беременности и кормлении грудью потребность в воде выше — уточните у врача. Если врач ограничил жидкость (болезни сердца или почек) — следуйте его назначению.'))


@dataclass(frozen=True)
class PlanItem:
    name: str
    target: float
    unit: str


@dataclass(frozen=True)
class Plan:
    id: str
    title: str
    description: str
    items: tuple


def _interp(anchors, x: float) -> float:
    if x <= anchors[0][0]:
        return anchors[0][1]
    for (x0, y0), (x1, y1) in zip(anchors, anchors[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return anchors[-1][1]


def _round_to(value: float, step: int) -> int:
    return int(round(value / step) * step)


def parse_sex(value):
    """'f' / 'm' -> как есть; None, '' и 'n' («не указывать») -> None."""
    if value is None or value in ("", "n"):
        return None
    if isinstance(value, str) and value.strip().lower() in SEXES:
        return value.strip().lower()
    raise ValidationError("Пол указан неверно")


def parse_age(value) -> int:
    err = ValidationError('Приложение рассчитано на возраст {0}–{1} лет', MIN_AGE, MAX_AGE)
    if isinstance(value, bool) or value is None:
        raise ValidationError("Укажите возраст числом")
    if isinstance(value, int):
        age = value
    elif isinstance(value, str):
        s = value.strip()
        if not s.isdecimal():
            raise ValidationError("Возраст — целое число, например 25")
        if len(s) > 3:
            raise err
        age = int(s)
    else:
        raise ValidationError("Укажите возраст числом")
    if not MIN_AGE <= age <= MAX_AGE:
        raise err
    return age


def stride_length_m(age, sex=None) -> float:
    """Средняя длина шага для оценки шагов по расстоянию (если возраст неизвестен — 0,7 м)."""
    try:
        a = parse_age(age)
        k = _STRIDE_SEX_FACTOR[parse_sex(sex)] if a >= 14 else 1.0
        return round(_interp(_STRIDE_ANCHORS, a) * k, 3)
    except ValidationError:
        return 0.7


def _activity_minutes(age: int) -> int:
    """Минуты умеренной/интенсивной активности в день (уровень «Баланс»)."""
    if age <= 17:
        return 60                                    # ориентир ВОЗ для детей и подростков
    return _round_to(_interp(((18, 45), (64, 30)), min(age, 64)), 5) if age < 65 else 30


def water_ml_for_age(age, sex=None) -> int:
    """Рекомендуемый объём питья в день, мл. EFSA (2010), питьё без воды из еды (≈80 % общего потребления воды):
    9–13 лет — 1,5 л (девочки) / 1,68 л (мальчики); с 14 лет и взрослые, в т.ч. пожилые, — 1,6 л (женщины) / 2,0 л (мужчины).
    Пол не спрашивается, поэтому берётся середина: 1600 мл до 13 лет, 1800 мл с 14 лет."""
    young, adult = _WATER_BY_SEX[parse_sex(sex)]
    return young if parse_age(age) <= 13 else adult


def validate_water_amount(value) -> float:
    ml = logic.validate_log_value(value)
    if ml > MAX_WATER_ADD:
        raise ValidationError('Больше {0} мл за раз — проверьте число', MAX_WATER_ADD)
    return ml


def validate_water_target(value) -> float:
    ml = logic.validate_target(value)
    if not MIN_WATER_TARGET <= ml <= MAX_WATER_TARGET:
        raise ValidationError('Норма воды — от {0} до {1} мл в день', MIN_WATER_TARGET, MAX_WATER_TARGET)
    return ml


def plans_for_age(age, sex=None) -> tuple:
    """Три уровня нагрузки для этого возраста и пола. Шаги и минуты активности у мужчин и женщин одинаковы (так в
    рекомендациях ВОЗ); пол влияет на норму воды (EFSA), длину шага и подбор домашних упражнений."""
    age = parse_age(age)
    sex = parse_sex(sex)
    steps = _interp(_STEPS_ANCHORS, age)
    minutes = _activity_minutes(age)
    senior = age >= 65
    cap = 10000 if senior else 15000
    levels = (("light", tr('Лёгкий'), 0.75, 0.6, tr('Мягкий старт — для начала или трудных дней')),
              ("balance", tr('Баланс'), 1.0, 1.0, tr('Рекомендуемая нагрузка для вашего возраста')),
              ("active", tr('Активный'), 1.25, 1.3, tr('Больше нагрузки, если чувствуете себя отлично')))
    result = []
    for lid, title, k_steps, k_min, text in levels:
        n_steps = min(cap, _round_to(steps * k_steps, 50))
        n_min = max(10, _round_to(minutes * k_min, 5))
        items = [PlanItem(tr('Шаги'), n_steps, tr('шагов'))]
        if age <= 17:
            items += [PlanItem(tr('Активные игры и спорт'), n_min, tr('мин')),
                      PlanItem(tr('Зарядка'), 10 if lid != "light" else 5, tr('мин'))]
        elif senior:
            items += [PlanItem(tr('Прогулка и зарядка'), n_min, tr('мин')),
                      PlanItem(tr('Равновесие и растяжка'), 10 if lid != "light" else 5, tr('мин'))]
        else:
            items += [PlanItem(tr('Тренировка'), n_min, tr('мин')),
                      PlanItem(tr('Растяжка'), 10 if lid != "light" else 5, tr('мин'))]
        if age >= 46:                                  # ВОЗ: силовые упражнения не реже 2 дней в неделю; после 45 — для мышц и костей
            items.append(PlanItem(tr('Силовая зарядка для костей и мышц') if sex == "f" else tr('Силовая зарядка'),
                                  5 if lid == "light" else 10, tr('мин')))
        items.append(PlanItem(tr(WATER_NAME), water_ml_for_age(age, sex), tr(WATER_UNIT)))
        sex_word = {"f": tr(' · женщина'), "m": tr(' · мужчина'), None: ""}[sex]
        result.append(Plan(f"age{age}{sex or ''}-{lid}", tr('{0} · {1} лет{2}', title, age, sex_word), text, tuple(items)))
    return tuple(result)


def validate_plan_title(title) -> str:
    title = " ".join(title.split()) if isinstance(title, str) else ""
    if not title:
        return tr(DEFAULT_CUSTOM_TITLE)
    if len(title) > MAX_PLAN_TITLE:
        raise ValidationError('Название плана длиннее {0} символов', MAX_PLAN_TITLE)
    return title


def parse_custom_plan(text) -> list:
    """Многострочный текст «Название; норма; единица» -> список PlanItem."""
    if not isinstance(text, str) or not text.strip():
        raise ValidationError("Опишите хотя бы одну цель")
    items, seen = [], set()
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split(";")]
        if len(parts) != 3:
            raise ValidationError('Строка {0}: формат «Название; норма; единица»', n)
        try:
            name, target, unit = logic.validate_goal(*parts)
        except ValidationError as ex:
            raise ValidationError('Строка {0}: {1}', n, ex) from None
        if name.casefold() in seen:
            raise ValidationError('Строка {0}: цель «{1}» уже есть в плане', n, name)
        seen.add(name.casefold())
        items.append(PlanItem(name, target, unit))
        if len(items) > MAX_PLAN_ITEMS:
            raise ValidationError('Не больше {0} целей в плане', MAX_PLAN_ITEMS)
    if not items:
        raise ValidationError("Опишите хотя бы одну цель")
    return items
