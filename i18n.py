"""Переводы: русский (исходный язык), казахский, английский.

Ключ перевода — русский текст (как msgid в gettext), поэтому в русском режиме всё работает без каталога.
Сообщения об ошибках переводятся ЛЕНИВО (в момент показа), поэтому смена языка действует сразу.
`tr(text, *args, **kw)` — перевести и подставить {0}, {name}; `N_(text)` — только пометить для каталога.
"""
from __future__ import annotations

import importlib
from typing import Optional

LANGS = ("ru", "kk", "en")
NATIVE_NAMES = {"ru": "Русский", "kk": "Қазақша", "en": "English"}
STT_LOCALES = {"ru": "ru_RU", "kk": "kk_KZ", "en": "en_US"}
_lang = "ru"
_catalogs: dict = {}


def N_(text: str) -> str:
    """Пометка строки для каталога без перевода (для констант уровня модуля)."""
    return text


def set_language(lang: Optional[str]) -> str:
    global _lang
    _lang = lang if lang in LANGS else "ru"
    return _lang


def get_language() -> str:
    return _lang


def _catalog(lang: str) -> dict:
    if lang not in _catalogs:
        _catalogs[lang] = importlib.import_module(f"habits.locales.{lang}").CATALOG if lang != "ru" else {}
    return _catalogs[lang]


def translate(text: str, lang: Optional[str] = None) -> str:
    lang = lang or _lang
    return text if lang == "ru" else _catalog(lang).get(text, text)


def tr(text: str, *args, **kw) -> str:
    out = translate(text)
    if args or kw:
        try:
            return out.format(*args, **kw)
        except (IndexError, KeyError, ValueError):
            try:
                return text.format(*args, **kw)           # запасной вариант: русский текст
            except (IndexError, KeyError, ValueError):
                return out
    return out


_reverse_exact: dict = {}
_reverse_fold: dict = {}


def localize(text: str) -> str:
    """Название из базы (например, цель «Шаги», созданная на другом языке) -> на текущем языке.
    Переводятся только точные совпадения со стандартными строками; пользовательские названия не меняются.
    Сначала ищется точное совпадение (чтобы «steps» — единица — не путалось с «Steps» — названием), затем без учёта регистра."""
    if not isinstance(text, str) or not text:
        return text
    if not _reverse_exact:
        for lg in ("kk", "en"):
            for ru, t in _catalog(lg).items():
                if "{" in ru or len(ru) > 40:
                    continue
                _reverse_exact.setdefault(t.strip(), ru)
                _reverse_fold.setdefault(t.casefold().strip(), ru)
        for lg in ("kk", "en"):                 # русские ключи приоритетнее случайных совпадений переводов
            for ru in _catalog(lg):
                if "{" not in ru and len(ru) <= 40:
                    _reverse_exact[ru.strip()] = ru
                    _reverse_fold[ru.casefold().strip()] = ru
    key = text.strip()
    msgid = _reverse_exact.get(key) or _reverse_fold.get(key.casefold())
    return tr(msgid) if msgid else text


def variants(text: str) -> set:
    """Все переводы строки (для сопоставления названий целей, созданных на другом языке)."""
    return {text} | {translate(text, lg) for lg in LANGS}


class LocalizedError(Exception):
    """Ошибка с русским шаблоном: str(ex) переводится на текущий язык в момент показа."""

    def __init__(self, template: str = "", *args, **params):
        super().__init__(template)
        self.template, self.args_, self.params = template, args, params

    def __str__(self) -> str:
        return tr(self.template, *self.args_, **self.params)
