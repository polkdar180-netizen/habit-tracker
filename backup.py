"""Резервное копирование и восстановление (JSON + контрольная сумма SHA-256)."""
from __future__ import annotations

import hashlib
import json
import os
import math
from datetime import date, datetime
from typing import NamedTuple

from . import geo, logic, meds as meds_mod
from .i18n import LocalizedError, N_, tr
from .storage import Storage

APP_ID = "habit-tracker"
BACKUP_VERSION = 4
SUPPORTED_VERSIONS = (1, 2, 3, 4)   # v1 — без прогулок; v2 — без лекарств; v3 — без режима болезни и занятий


class BackupData(NamedTuple):
    goals: list
    logs: list
    walks: list
    points: list
    settings: object  # dict или None (v1: настройки не трогаем)
    meds: list
    med_times: list
    daily_steps: list
    rest_days: list
    sessions: list


class BackupError(LocalizedError):
    """Файл копии повреждён, не подходит или не может быть записан."""


def _checksum(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def export_data(storage: Storage, now: datetime | None = None) -> dict:
    goals, logs = storage.export_rows()
    payload = {"goals": goals, "logs": logs, **storage.export_extra()}
    return {"app": APP_ID, "version": BACKUP_VERSION,
            "created_at": (now or datetime.now()).isoformat(timespec="seconds"),
            "data": payload, "checksum": _checksum(payload)}


def _num(v, lo=0.0, hi=float("inf")) -> bool:
    return (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= v <= hi)


def validate_backup(data) -> BackupData:
    """Полная проверка структуры. Возвращает BackupData или бросает BackupError."""
    if not isinstance(data, dict) or data.get("app") != APP_ID:
        raise BackupError("Это не файл резервной копии приложения")
    if data.get("version") not in SUPPORTED_VERSIONS:
        raise BackupError('Неподдерживаемая версия копии: {0}', data.get('version'))
    payload = data.get("data")
    if not isinstance(payload, dict):
        raise BackupError("В файле нет данных")
    if data.get("checksum") != _checksum(payload):
        raise BackupError("Контрольная сумма не совпала: файл повреждён или изменён")
    goals, logs = payload.get("goals"), payload.get("logs")
    if not isinstance(goals, list) or not isinstance(logs, list):
        raise BackupError("Неверная структура данных")
    walks = payload.get("walks", [])
    points = payload.get("route_points", [])
    settings = payload.get("settings")        # в версии 1 отсутствует -> None
    meds = payload.get("medications", [])
    med_times = payload.get("medication_times", [])
    daily_steps = payload.get("daily_steps", [])
    rest_days = payload.get("rest_days", [])
    sessions = payload.get("planned_sessions", [])
    if (not isinstance(rest_days, list) or not isinstance(sessions, list)):
        raise BackupError("Неверная структура данных")
    if (not isinstance(walks, list) or not isinstance(points, list) or not isinstance(meds, list)
            or not isinstance(med_times, list) or not isinstance(daily_steps, list)
            or (settings is not None and not isinstance(settings, dict))):
        raise BackupError("Неверная структура данных")
    try:
        goal_ids = set()
        for g in goals:
            gid = g["id"]
            if not isinstance(gid, int) or gid <= 0 or gid in goal_ids:
                raise BackupError("Некорректные или повторяющиеся id целей")
            goal_ids.add(gid)
            logic.validate_goal(g["name"], g["daily_target"], g["unit"])
            date.fromisoformat(g["created_on"])
        log_ids = set()
        for l in logs:
            lid = l["id"]
            if not isinstance(lid, int) or lid <= 0 or lid in log_ids:
                raise BackupError("Некорректные или повторяющиеся id записей")
            log_ids.add(lid)
            if l["goal_id"] not in goal_ids:
                raise BackupError("Запись ссылается на несуществующую цель")
            logic.validate_log_value(l["value"])
            date.fromisoformat(l["log_date"])
        walk_ids = set()
        for w in walks:
            wid = w["id"]
            if not isinstance(wid, int) or wid <= 0 or wid in walk_ids:
                raise BackupError("Некорректные или повторяющиеся id прогулок")
            walk_ids.add(wid)
            datetime.fromisoformat(w["started_at"])
            datetime.fromisoformat(w["ended_at"])
            if (not isinstance(w["steps"], int) or isinstance(w["steps"], bool) or w["steps"] < 0
                    or not _num(w["distance_m"]) or not _num(w["duration_s"])
                    or w["source"] not in ("sensor", "gps_estimate", "none")):
                raise BackupError("Некорректные данные прогулки")
        point_ids = set()
        for p in points:
            pid = p["id"]
            if not isinstance(pid, int) or pid <= 0 or pid in point_ids:
                raise BackupError("Некорректные или повторяющиеся id точек")
            point_ids.add(pid)
            if (p["walk_id"] not in walk_ids or not isinstance(p["seq"], int)
                    or not geo.valid_coord(p["lat"], p["lon"]) or not _num(p["ts"], -1e18, 1e18)
                    or (p.get("accuracy") is not None and not _num(p["accuracy"]))):
                raise BackupError("Некорректная точка маршрута")
        med_ids = set()
        for m in meds:
            mid = m["id"]
            if not isinstance(mid, int) or isinstance(mid, bool) or mid <= 0 or mid in med_ids:
                raise BackupError("Некорректные или повторяющиеся id лекарств")
            med_ids.add(mid)
            meds_mod.validate_medication(m["name"], m.get("dose", ""), ["08:00"], m["days_mask"])
            if m.get("active", 1) not in (0, 1, True, False):
                raise BackupError("Некорректное состояние лекарства")
        time_ids, seen_pairs = set(), set()
        for t in med_times:
            tid = t["id"]
            if not isinstance(tid, int) or isinstance(tid, bool) or tid <= 0 or tid in time_ids:
                raise BackupError("Некорректные или повторяющиеся id времени приёма")
            time_ids.add(tid)
            pair = (t["medication_id"], meds_mod.parse_time(t["at"]))
            if pair[0] not in med_ids or pair[1] != t["at"] or pair in seen_pairs:
                raise BackupError("Некорректное время приёма")
            seen_pairs.add(pair)
        days = set()
        for d in daily_steps:
            day = date.fromisoformat(d["day"]).isoformat()
            if (day in days or not isinstance(d["steps"], int) or isinstance(d["steps"], bool)
                    or not 0 <= d["steps"] <= 200_000 or d.get("estimated", 0) not in (0, 1, True, False)):
                raise BackupError("Некорректные шаги за день")
            days.add(day)
        rdays = set()
        for r in rest_days:
            day = date.fromisoformat(r["day"]).isoformat()
            if day in rdays or not isinstance(r.get("reason", "rest"), str) or len(r.get("reason", "rest")) > 30:
                raise BackupError("Некорректные дни отдыха")
            rdays.add(day)
        sids = set()
        for x in sessions:
            sid = x["id"]
            if (not isinstance(sid, int) or isinstance(sid, bool) or sid <= 0 or sid in sids
                    or x["kind"] not in ("stretch", "home") or not isinstance(x["title"], str)
                    or not 1 <= len(x["title"]) <= 60 or x.get("done", 0) not in (0, 1, True, False)):
                raise BackupError("Некорректные запланированные занятия")
            datetime.fromisoformat(x["when_at"])
            sids.add(sid)
        if settings is not None:
            for k, v in settings.items():
                if not isinstance(k, str) or not isinstance(v, str) or len(k) > 50 or len(v) > 500:
                    raise BackupError("Некорректные настройки в копии")
    except BackupError:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise BackupError('Повреждённые данные в копии: {0}', exc) from None
    return BackupData(goals, logs, walks, points, settings, meds, med_times, daily_steps, rest_days, sessions)


def write_backup_file(storage: Storage, directory: str, now: datetime | None = None,
                      prefix: str = "backup", keep: int = 20) -> str:
    now = now or datetime.now()
    try:
        os.makedirs(directory, exist_ok=True)
        base = f"{prefix}_{now:%Y%m%d_%H%M%S}"
        path, n = os.path.join(directory, base + ".json"), 1
        while os.path.exists(path):
            path = os.path.join(directory, f"{base}_{n}.json")
            n += 1
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(export_data(storage, now), f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)  # атомарно: половинчатого файла не бывает
    except OSError as exc:
        raise BackupError('Не удалось записать копию: {0}', exc) from None
    for old in list_backups(directory)[keep:]:
        try:
            os.remove(old)
        except OSError:
            pass
    return path


def list_backups(directory: str) -> list:
    """Пути к копиям, новые первыми."""
    if not os.path.isdir(directory):
        return []
    names = [n for n in os.listdir(directory) if n.endswith(".json")]
    return [os.path.join(directory, n) for n in sorted(names, reverse=True)]


def read_backup_file(path: str) -> BackupData:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        raise BackupError("Файл не найден") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise BackupError("Файл не является корректным JSON") from None
    except OSError as exc:
        raise BackupError('Не удалось прочитать файл: {0}', exc) from None
    return validate_backup(data)


def restore_backup(storage: Storage, path: str, backup_dir: str) -> None:
    """Проверяет копию, делает страховочную копию текущих данных, затем заменяет данные."""
    d = read_backup_file(path)                    # 1. сначала проверка — БД не трогаем
    write_backup_file(storage, backup_dir, prefix="before_restore")  # 2. страховка
    storage.replace_all(d.goals, d.logs, d.walks, d.points, d.settings, d.meds, d.med_times, d.daily_steps,
                        d.rest_days, d.sessions)                 # 3. атомарная замена
