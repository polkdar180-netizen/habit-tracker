"""Счётчик шагов по сигналу акселерометра (чистая логика, без Flet).

Идея: длина вектора ускорения содержит постоянную гравитацию (~9,8 м/с²) и колебания от шагов.
1) гравитация оценивается экспоненциальным сглаживанием и вычитается (фильтр высоких частот);
2) шаг = выброс выше порога `high`; новый шаг возможен после падения ниже `low` (гистерезис)
   и не раньше чем через `min_interval` секунд (не более ~4 шагов/с).
Ограничения: считает только пока приложение получает данные датчика (экран включён);
встряхивание телефона в руке тоже может дать «шаги».
"""
from __future__ import annotations

import math
from datetime import datetime


def normalize_timestamp(value, fallback: float) -> float:
    """Время события -> секунды. Понимает секунды, миллисекунды, микросекунды и datetime."""
    if isinstance(value, datetime):
        return value.timestamp()
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value <= 0):
        return fallback
    if value > 1e14:
        return value / 1e6
    if value > 1e11:
        return value / 1e3
    return float(value)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


class StepDetector:
    def __init__(self, high: float = 1.3, low: float = 0.6, min_interval: float = 0.25,
                 max_gap: float = 2.0, max_dynamic: float = 30.0, warmup: int = 5, tau: float = 1.0):
        if not (0 < low < high) or min_interval <= 0 or tau <= 0:
            raise ValueError("Некорректные параметры детектора")
        self.high, self.low, self.min_interval = high, low, min_interval
        self.max_gap, self.max_dynamic, self.warmup, self.tau = max_gap, max_dynamic, warmup, tau
        self.steps = 0
        self.reset()

    def reset(self) -> None:
        self.steps = 0
        self._soft_reset()
        self._last_step_t = None

    def _soft_reset(self) -> None:
        self._g = None
        self._last_t = None
        self._above = False
        self._n = 0

    def feed(self, t: float, x: float, y: float, z: float) -> bool:
        """Передать отсчёт акселерометра. True — если засчитан новый шаг."""
        if not (_is_num(t) and _is_num(x) and _is_num(y) and _is_num(z)):
            return False
        if self._last_t is not None:
            dt = t - self._last_t
            if dt <= 0:
                return False           # дубликат или время идёт назад
            if dt > self.max_gap:
                self._soft_reset()     # потеряли связь с датчиком: шаги сохраняем, фильтр сбрасываем
        m = math.sqrt(x * x + y * y + z * z)
        if self._g is None:
            self._g = m
        else:
            a = 1.0 - math.exp(-(t - self._last_t) / self.tau)
            self._g += a * (m - self._g)
        self._last_t = t
        self._n += 1
        if self._n <= self.warmup:
            return False
        dyn = m - self._g
        if abs(dyn) > self.max_dynamic:      # удар, падение, резкая встряска
            self._above = False
            return False
        if not self._above:
            if dyn > self.high:
                self._above = True
                if self._last_step_t is None or t - self._last_step_t >= self.min_interval:
                    self.steps += 1
                    self._last_step_t = t
                    return True
        elif dyn < self.low:
            self._above = False
        return False
