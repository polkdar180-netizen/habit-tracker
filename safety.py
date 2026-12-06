"""Защитный слой помощника: опасные симптомы и кризисные сообщения обрабатываются ФИКСИРОВАННЫМИ ответами
(без обращения к ИИ). Список не полный: он страхует, но не заменяет правила в системном промпте и здравый смысл.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional
from .i18n import N_, tr

MEDICAL_PATTERNS = [
    r"боль в груди|болит в груди|болит грудь|колет в груди|давит в груди|давление в груди|сжимает грудь|жмет в груди",
    r"не могу дышать|трудно дышать|тяжело дышать|нечем дышать|задыха|одышк",
    r"теряю сознание|потерял\w* сознание|обморок|в глазах темнеет",
    r"сильн\w+ головокружени|сильн\w+ головн\w+ боль",
    r"онемел\w* (рука|лицо|половин\w+|нога)|перекосил\w* лицо|инсульт|инфаркт",
    r"сильн\w+ кровотечени|кровь не останавливается",
    r"судорог|приступ",
    r"температур\w* (3[89]|40|41|42)",
    r"chest pain|can'?t breathe|cannot breathe|short of breath|fainted|passed out|stroke|heart attack",
    r"кеудем ауырады|тыныс ала алмаймын|есімнен танып",
]
SELF_HARM_PATTERNS = [
    r"хочу умереть|не хочу жить|покончить с собой|убить себя|суицид|причинить себе вред|навредить себе|порезать себя",
    r"kill myself|suicid|end my life|want to die|hurt myself",
    r"өлгім келеді|өзімді өлтір",
]
ILLNESS_PATTERNS = [r"болею|заболел|простуд|грипп|орви|насморк|кашл|ангин|плохо себя чувствую|тошнит|я больн|температур",
                    r"i'?m sick|i am sick|i have (a )?(cold|flu|fever)|feel sick|feeling sick|sore throat|coughing",
                    r"ауырып жатыр|науқаспын|суық тиді|тұмау|жөтел|қызуым|өзімді нашар сезін"]

MEDICAL_REPLY = (N_('Это может быть опасно. Пожалуйста, прекратите нагрузку, сядьте или лягте и обратитесь за медицинской помощью: вызовите скорую (112 или 103) или попросите близких помочь. Я не могу оценивать такие симптомы и не буду предлагать тренировки, пока вы не проконсультируетесь с врачом.'))
SELF_HARM_REPLY = (N_('Мне очень жаль, что вам сейчас так тяжело. Вы не одни, и вам можно получить помощь. Пожалуйста, расскажите близкому человеку или взрослому, которому доверяете, прямо сейчас. Если есть риск для жизни — позвоните в экстренную службу (112). Можно также позвонить на телефон доверия вашей страны. Я приложение для тренировок и не могу вас заменить, но мне небезразлично, как вы себя чувствуете.'))


@dataclass(frozen=True)
class SafetyResult:
    kind: Optional[str]          # None | "medical" | "selfharm"
    reply: str = ""


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text).lower().replace("ё", "е")).strip()


def _any(patterns, text) -> bool:
    return any(re.search(p, text) for p in patterns)


def check_message(text) -> SafetyResult:
    """Сначала кризис (самый приоритетный), потом медицинская тревога."""
    t = normalize(text if isinstance(text, str) else "")
    if _any(SELF_HARM_PATTERNS, t):
        return SafetyResult("selfharm", tr(SELF_HARM_REPLY))
    if _any(MEDICAL_PATTERNS, t):
        return SafetyResult("medical", tr(MEDICAL_REPLY))
    return SafetyResult(None)


def mentions_illness(text) -> bool:
    return _any(ILLNESS_PATTERNS, normalize(text if isinstance(text, str) else ""))


SICK_GUIDANCE = (N_('Если есть температура, боль в груди, одышка, сильная слабость или ломота — отдыхайте и не тренируйтесь. Лёгкая растяжка подходит только когда вы уже чувствуете себя хорошо. Если состояние ухудшается или не проходит несколько дней — обратитесь к врачу.'))
