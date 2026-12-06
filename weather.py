"""Погода (Open-Meteo, без ключа) и оценка «можно ли гулять». Данные: Open-Meteo.com, лицензия CC BY 4.0
(бесплатно для некоммерческого использования — до 10 000 запросов в день)."""
from __future__ import annotations

import json
import math
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Optional

from . import geo
from .i18n import LocalizedError, N_, tr

API = "https://api.open-meteo.com/v1/forecast"
CURRENT_VARS = "temperature_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m,wind_gusts_10m"
ATTRIBUTION = N_('Данные погоды: Open-Meteo.com (CC BY 4.0)')
MAX_AGE = timedelta(hours=3)


class WeatherError(LocalizedError):
    pass


@dataclass(frozen=True)
class Weather:
    time: datetime
    temp: float
    apparent: float
    precip_mm: float
    code: int
    wind_kmh: float
    gust_kmh: float


@dataclass(frozen=True)
class Assessment:
    level: str                 # good | caution | bad
    reasons: tuple
    advice: str


WMO = {0: N_('ясно'), 1: N_('в основном ясно'), 2: N_('переменная облачность'), 3: N_('пасмурно'), 45: N_('туман'), 48: N_('изморозь, туман'),
       51: N_('лёгкая морось'), 53: N_('морось'), 55: N_('сильная морось'), 56: N_('ледяная морось'), 57: N_('сильная ледяная морось'),
       61: N_('небольшой дождь'), 63: N_('дождь'), 65: N_('сильный дождь'), 66: N_('ледяной дождь'), 67: N_('сильный ледяной дождь'),
       71: N_('небольшой снег'), 73: N_('снег'), 75: N_('сильный снег'), 77: N_('снежная крупа'), 80: N_('кратковременный дождь'),
       81: N_('ливень'), 82: N_('сильный ливень'), 85: N_('снегопад'), 86: N_('сильный снегопад'), 95: N_('гроза'), 96: N_('гроза с градом'),
       99: N_('сильная гроза с градом')}
_BAD_CODES = {56: N_('ледяная морось'), 57: N_('ледяная морось'), 65: N_('сильный дождь'), 66: N_('ледяной дождь'),
              67: N_('ледяной дождь'), 75: N_('сильный снег'), 82: N_('сильный ливень'), 86: N_('сильный снегопад'),
              95: N_('гроза'), 96: N_('гроза с градом'), 99: N_('гроза с градом')}
_CAUTION_CODES = {45: N_('туман'), 48: N_('туман'), 53: N_('морось'), 55: N_('морось'), 61: N_('дождь'), 63: N_('дождь'), 71: N_('снег'), 73: N_('снег'),
                  77: N_('снежная крупа'), 80: N_('ливневый дождь'), 81: N_('ливень'), 85: N_('снегопад')}


def describe_code(code) -> str:
    return tr(WMO.get(code, N_('погода неизвестна')))


def build_url(lat, lon) -> str:
    """Координаты округляются до 0,01° (~1 км): точное местоположение серверу не нужно."""
    if not geo.valid_coord(lat, lon):
        raise WeatherError("Некорректные координаты")
    q = urllib.parse.urlencode({"latitude": f"{lat:.2f}", "longitude": f"{lon:.2f}", "current": CURRENT_VARS,
                                "timezone": "auto", "wind_speed_unit": "kmh", "temperature_unit": "celsius"})
    return f"{API}?{q}"


def _num(cur: dict, key: str, default: Optional[float] = None) -> float:
    v = cur.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        if default is not None:
            return default
        raise WeatherError('Нет данных: {0}', key)
    return float(v)


def parse_response(data) -> Weather:
    cur = data.get("current") if isinstance(data, dict) else None
    if not isinstance(cur, dict):
        raise WeatherError("Неожиданный ответ сервера погоды")
    try:
        t = datetime.fromisoformat(str(cur.get("time")))
    except ValueError:
        raise WeatherError("Нет времени наблюдения") from None
    temp = _num(cur, "temperature_2m")
    if not -90 <= temp <= 60:
        raise WeatherError("Нереальная температура в ответе")
    code = int(_num(cur, "weather_code", -1))
    return Weather(t, temp, _num(cur, "apparent_temperature", temp), max(0.0, _num(cur, "precipitation", 0.0)),
                   code, max(0.0, _num(cur, "wind_speed_10m", 0.0)), max(0.0, _num(cur, "wind_gusts_10m", 0.0)))


def default_transport(url: str, timeout: float) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "habit-tracker/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:          # noqa: S310 — фиксированный https-адрес
        return r.read(200_000)


def fetch_weather(lat, lon, transport: Callable = default_transport, timeout: float = 8.0) -> Weather:
    url = build_url(lat, lon)
    try:
        raw = transport(url, timeout)
        return parse_response(json.loads(raw))
    except WeatherError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as ex:
        raise WeatherError('Нет связи с сервером погоды: {0}', ex) from None
    except (ValueError, TypeError):
        raise WeatherError("Сервер погоды вернул некорректные данные") from None


def is_fresh(w: Weather, now: datetime) -> bool:
    return timedelta(0) <= now - w.time <= MAX_AGE or abs(now - w.time) <= timedelta(minutes=30)


def assess(w: Weather, age: int) -> Assessment:
    """Оценка по ощущаемой температуре, осадкам и ветру. Для детей до 13 и людей 65+ пороги строже."""
    sensitive = age <= 13 or age >= 65
    cold_bad, cold_warn = (-15, -5) if sensitive else (-20, -10)
    hot_bad, hot_warn = (32, 27) if sensitive else (35, 30)
    bad, warn = [], []
    t = w.apparent
    if t <= cold_bad: bad.append(tr('сильный холод ({0:.0f}°C по ощущению)', t))
    elif t <= cold_warn: warn.append(tr('холодно ({0:.0f}°C по ощущению)', t))
    if t >= hot_bad: bad.append(tr('сильная жара ({0:.0f}°C по ощущению)', t))
    elif t >= hot_warn: warn.append(tr('жарко ({0:.0f}°C по ощущению)', t))
    if w.code in _BAD_CODES: bad.append(tr(_BAD_CODES[w.code]))
    elif w.code in _CAUTION_CODES: warn.append(tr(_CAUTION_CODES[w.code]))
    if w.wind_kmh >= 50 or w.gust_kmh >= 70: bad.append(tr('сильный ветер ({0:.0f} км/ч)', max(w.wind_kmh, w.gust_kmh)))
    elif w.wind_kmh >= 35 or w.gust_kmh >= 50: warn.append(tr('сильный ветер ({0:.0f} км/ч)', max(w.wind_kmh, w.gust_kmh)))
    if w.precip_mm >= 2.5 and not bad: bad.append(tr('сильные осадки'))
    elif w.precip_mm >= 0.5 and w.code not in _CAUTION_CODES: warn.append(tr('осадки'))
    if bad:
        return Assessment("bad", tuple(dict.fromkeys(bad + warn)),
                          tr('На улице лучше не тренироваться — сегодня подойдёт домашняя тренировка.'))
    if warn:
        return Assessment("caution", tuple(dict.fromkeys(warn)),
                          tr('Гулять можно недолго и по погоде одевшись; если неприятно — выберите домашнюю тренировку.'))
    return Assessment("good", (), tr('Хорошая погода для прогулки.'))


def summary(w: Weather, a: Assessment) -> str:
    """Короткий текст для интерфейса и контекста ИИ (без координат)."""
    return (tr('{0}, {1:.0f}°C (ощущается {2:.0f}°C), ветер {3:.0f} км/ч; оценка: {4}', describe_code(w.code), w.temp, w.apparent, w.wind_kmh, a.level) + (f" ({', '.join(a.reasons)})" if a.reasons else ""))
