"""Геолокация: расстояние, фильтрация GPS-шума, проекция маршрута (чистая логика)."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional
from .i18n import N_, tr

EARTH_RADIUS_M = 6_371_008.8


def valid_coord(lat, lon) -> bool:
    return (all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                for v in (lat, lon)) and -90 <= lat <= 90 and -180 <= lon <= 180)


def haversine_m(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


@dataclass(frozen=True)
class RoutePoint:
    lat: float
    lon: float
    ts: float
    accuracy: float = 0.0


class RouteTracker:
    """Накапливает маршрут и отбрасывает ненадёжные точки."""

    def __init__(self, max_accuracy_m: float = 30.0, min_move_m: float = 5.0, max_speed_mps: float = 12.0):
        self.max_accuracy_m, self.min_move_m, self.max_speed_mps = max_accuracy_m, min_move_m, max_speed_mps
        self.reset()

    def reset(self) -> None:
        self.points: list = []
        self.distance_m = 0.0

    def add(self, lat, lon, ts, accuracy: Optional[float] = 0.0) -> str:
        """Возвращает: accepted | invalid | accuracy | time | jitter | jump."""
        if not valid_coord(lat, lon) or not isinstance(ts, (int, float)) or not math.isfinite(ts):
            return "invalid"
        if accuracy is None:
            accuracy = 0.0
        if not isinstance(accuracy, (int, float)) or not math.isfinite(accuracy) or accuracy < 0:
            return "invalid"
        if accuracy > self.max_accuracy_m:     # 0 = «точность неизвестна» — принимаем
            return "accuracy"
        if not self.points:
            self.points.append(RoutePoint(lat, lon, ts, accuracy))
            return "accepted"
        last = self.points[-1]
        dt = ts - last.ts
        if dt <= 0:
            return "time"
        d = haversine_m(last.lat, last.lon, lat, lon)
        if d < self.min_move_m:
            return "jitter"                    # стоим на месте, GPS «дрожит»
        if d / dt > self.max_speed_mps:
            return "jump"                      # скачок GPS
        self.distance_m += d
        self.points.append(RoutePoint(lat, lon, ts, accuracy))
        return "accepted"

    @property
    def duration_s(self) -> float:
        return self.points[-1].ts - self.points[0].ts if len(self.points) > 1 else 0.0


@dataclass(frozen=True)
class WalkSummary:
    steps: int
    source: str          # sensor | gps_estimate | none
    distance_m: float
    duration_s: float


def estimate_steps(distance_m: float, stride_m: float) -> int:
    if not isinstance(stride_m, (int, float)) or not math.isfinite(stride_m) or stride_m <= 0:
        raise ValueError("Длина шага должна быть положительной")
    return max(0, round(distance_m / stride_m))


def summarize_walk(sensor_steps: int, tracker: RouteTracker, stride_m: float, duration_s: float) -> WalkSummary:
    """Шаги берём с датчика; если датчик молчит, а GPS прошёл заметное расстояние — оцениваем по длине шага."""
    dist = tracker.distance_m
    if sensor_steps > 0:
        return WalkSummary(sensor_steps, "sensor", dist, duration_s)
    if dist >= 50:
        return WalkSummary(estimate_steps(dist, stride_m), "gps_estimate", dist, duration_s)
    return WalkSummary(0, "none", dist, duration_s)


def project_route(coords: list, width: float, height: float, pad: float = 12.0) -> list:
    """[(lat, lon)] -> [(x, y)] в пикселях с сохранением пропорций (север сверху)."""
    if not coords:
        return []
    lat0 = sum(c[0] for c in coords) / len(coords)
    k = math.cos(math.radians(lat0))
    xs = [c[1] * k for c in coords]
    ys = [-c[0] for c in coords]
    minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
    sx, sy = maxx - minx, maxy - miny
    aw, ah = max(1.0, width - 2 * pad), max(1.0, height - 2 * pad)
    if sx == 0 and sy == 0:
        return [(width / 2, height / 2)] * len(coords)
    scale = min(aw / sx if sx > 0 else math.inf, ah / sy if sy > 0 else math.inf)
    ox = pad + (aw - sx * scale) / 2
    oy = pad + (ah - sy * scale) / 2
    return [(ox + (x - minx) * scale, oy + (y - miny) * scale) for x, y in zip(xs, ys)]


def format_distance(m: float) -> str:
    return tr('{0:.0f} м', m) if m < 1000 else tr('{0:.2f} км', m / 1000)


def format_duration(s: float) -> str:
    s = int(max(0, s))
    h, rem = divmod(s, 3600)
    mi, sec = divmod(rem, 60)
    return f"{h}:{mi:02d}:{sec:02d}" if h else f"{mi:02d}:{sec:02d}"
