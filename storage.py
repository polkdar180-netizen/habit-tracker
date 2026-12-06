"""Хранилище SQLite. Только локально, без сети. Потокобезопасно (Flet вызывает обработчики из разных потоков)."""
from __future__ import annotations

import functools
import math
import sqlite3
import threading
from datetime import date, datetime, timedelta

from . import geo, logic, meds as meds_mod, pedometer, plans, workouts
from .logic import Goal, ValidationError
from .i18n import N_, tr

MAX_WALK_STEPS = 200_000
MAX_WALK_DISTANCE_M = 500_000
MAX_WALK_SECONDS = 172_800
MAX_WALK_POINTS = 20_000
MAX_SICK_DAYS = 14                   # дольше — считаем, что пользователь забыл выключить режим
DEVICE_PREFIXES = ("secret_", "dev_")   # настройки конкретного телефона: не попадают в копии и не затираются при восстановлении
WALK_SOURCES = ("sensor", "gps_estimate", "none")

SCHEMA = """
CREATE TABLE IF NOT EXISTS goals(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    daily_target REAL NOT NULL CHECK(daily_target > 0),
    unit TEXT NOT NULL,
    created_on TEXT NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS activity_logs(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    log_date TEXT NOT NULL,
    value REAL NOT NULL CHECK(value > 0),
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_logs_goal_date ON activity_logs(goal_id, log_date);
CREATE TABLE IF NOT EXISTS settings(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS walks(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    ended_at TEXT NOT NULL,
    steps INTEGER NOT NULL CHECK(steps >= 0),
    distance_m REAL NOT NULL CHECK(distance_m >= 0),
    duration_s REAL NOT NULL CHECK(duration_s >= 0),
    source TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS route_points(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    walk_id INTEGER NOT NULL REFERENCES walks(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    accuracy REAL,
    ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_points_walk ON route_points(walk_id, seq);
CREATE TABLE IF NOT EXISTS medications(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    dose TEXT NOT NULL DEFAULT '',
    days_mask INTEGER NOT NULL CHECK(days_mask BETWEEN 1 AND 127),
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS medication_times(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    medication_id INTEGER NOT NULL REFERENCES medications(id) ON DELETE CASCADE,
    at TEXT NOT NULL,
    UNIQUE(medication_id, at)
);
CREATE TABLE IF NOT EXISTS rest_days(
    day TEXT PRIMARY KEY,
    reason TEXT NOT NULL DEFAULT 'rest'
);
CREATE TABLE IF NOT EXISTS planned_sessions(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK(kind IN ('stretch','home')),
    title TEXT NOT NULL,
    when_at TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS daily_steps(
    day TEXT PRIMARY KEY,
    steps INTEGER NOT NULL CHECK(steps >= 0),
    estimated INTEGER NOT NULL DEFAULT 0
);
"""


def _locked(fn):
    @functools.wraps(fn)
    def wrapper(self, *a, **kw):
        with self._lock:
            return fn(self, *a, **kw)
    return wrapper


class Storage:
    def __init__(self, path: str = ":memory:"):
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)

    def close(self):
        self.conn.close()

    # ---------- цели ----------
    @staticmethod
    def _goal(r) -> Goal:
        return Goal(r["id"], r["name"], r["daily_target"], r["unit"],
                    date.fromisoformat(r["created_on"]), bool(r["archived"]))

    @_locked
    def add_goal(self, name, target, unit, today: date) -> int:
        name, target, unit = logic.validate_goal(name, target, unit)
        if any(g.name.casefold() == name.casefold() for g in self.list_goals()):
            raise ValidationError("Цель с таким названием уже существует")
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO goals(name, daily_target, unit, created_on) VALUES(?,?,?,?)",
                (name, target, unit, today.isoformat()))
        return cur.lastrowid

    @_locked
    def list_goals(self, include_archived: bool = False) -> list:
        q = "SELECT * FROM goals" + ("" if include_archived else " WHERE archived=0") + " ORDER BY id"
        return [self._goal(r) for r in self.conn.execute(q)]

    @_locked
    def get_goal(self, goal_id: int):
        r = self.conn.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
        return self._goal(r) if r else None

    @_locked
    def delete_goal(self, goal_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM goals WHERE id=?", (goal_id,))

    @_locked
    def apply_plan(self, items, today: date) -> tuple:
        """Применяет план: новые цели создаёт, у существующих (по имени) обновляет норму. История сохраняется."""
        prepared = [logic.validate_goal(i.name, i.target, i.unit) for i in items]
        if not prepared:
            raise ValidationError("В плане нет целей")
        existing = {g.name.casefold(): g for g in self.list_goals()}
        created = updated = 0
        with self.conn:
            for name, target, unit in prepared:
                g = existing.get(name.casefold())
                if g:
                    self.conn.execute("UPDATE goals SET daily_target=?, unit=? WHERE id=?", (target, unit, g.id))
                    updated += 1
                else:
                    self.conn.execute(
                        "INSERT INTO goals(name, daily_target, unit, created_on) VALUES(?,?,?,?)",
                        (name, target, unit, today.isoformat()))
                    created += 1
        return created, updated

    @_locked
    def set_goal_target(self, goal_id: int, target) -> None:
        target = logic.validate_target(target)
        if self.get_goal(goal_id) is None:
            raise ValidationError("Цель не найдена")
        with self.conn:
            self.conn.execute("UPDATE goals SET daily_target=? WHERE id=?", (target, goal_id))

    # ---------- вода ----------
    @_locked
    def add_water(self, goal_id: int, ml, day: date, today: date) -> int:
        ml = plans.validate_water_amount(ml)
        if self.totals_for_goal(goal_id).get(day, 0.0) + ml > plans.MAX_WATER_DAY:
            raise ValidationError('За день уже достаточно: больше {0} мл пить не нужно', plans.MAX_WATER_DAY)
        return self.add_log(goal_id, ml, day, today, note="water")

    @_locked
    def undo_last_water(self, goal_id: int, day: date) -> bool:
        r = self.conn.execute("SELECT id FROM activity_logs WHERE goal_id=? AND log_date=? AND note='water' "
                              "ORDER BY id DESC LIMIT 1", (goal_id, day.isoformat())).fetchone()
        if not r:
            return False
        with self.conn:
            self.conn.execute("DELETE FROM activity_logs WHERE id=?", (r["id"],))
        return True

    # ---------- записи ----------
    @_locked
    def add_log(self, goal_id: int, value, day: date, today: date, note: str = "") -> int:
        if self.get_goal(goal_id) is None:
            raise ValidationError("Цель не найдена")
        value = logic.validate_log_value(value)
        day = logic.validate_log_date(day, today)
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO activity_logs(goal_id, log_date, value, note, created_at) VALUES(?,?,?,?,?)",
                (goal_id, day.isoformat(), value, (note or "")[:200], datetime.now().isoformat()))
        return cur.lastrowid

    @_locked
    def totals_for_goal(self, goal_id: int) -> dict:
        rows = self.conn.execute(
            "SELECT log_date, SUM(value) s FROM activity_logs WHERE goal_id=? GROUP BY log_date", (goal_id,))
        return {date.fromisoformat(r["log_date"]): r["s"] for r in rows}

    # ---------- настройки / профиль ----------
    @_locked
    def set_setting(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                              "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))

    @_locked
    def get_setting(self, key: str, default=None):
        r = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default

    @_locked
    def delete_setting(self, key: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM settings WHERE key=?", (key,))

    # ---------- прогулки и маршруты ----------
    @_locked
    def save_walk(self, started_at: datetime, ended_at: datetime, steps: int, distance_m: float,
                  duration_s: float, source: str, points: list, steps_goal_id=None) -> int:
        """Сохраняет прогулку, точки маршрута и (если есть цель «шаги») запись о шагах — одной транзакцией."""
        if not isinstance(started_at, datetime) or not isinstance(ended_at, datetime) or ended_at < started_at:
            raise ValidationError("Время прогулки указано неверно")
        if ended_at > datetime.now() + timedelta(minutes=5):   # допуск на расхождение часов
            raise ValidationError("Прогулка не может быть в будущем")
        if isinstance(steps, bool) or not isinstance(steps, int) or not 0 <= steps <= MAX_WALK_STEPS:
            raise ValidationError("Число шагов указано неверно")
        for v, hi, nm in ((distance_m, MAX_WALK_DISTANCE_M, tr('Расстояние')), (duration_s, MAX_WALK_SECONDS, tr('Длительность'))):
            if (isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                    or not 0 <= v <= hi):
                raise ValidationError('{0} указано неверно', nm)
        if source not in WALK_SOURCES:
            raise ValidationError("Неизвестный источник шагов")
        if len(points) > MAX_WALK_POINTS:
            raise ValidationError("Слишком много точек маршрута")
        if not all(geo.valid_coord(p.lat, p.lon) for p in points):
            raise ValidationError("Некорректные координаты маршрута")
        log_day = None
        if steps_goal_id is not None and steps > 0 and self.get_goal(steps_goal_id):
            log_day = logic.validate_log_date(started_at.date(), ended_at.date())
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO walks(started_at, ended_at, steps, distance_m, duration_s, source) VALUES(?,?,?,?,?,?)",
                (started_at.isoformat(), ended_at.isoformat(), steps, float(distance_m), float(duration_s), source))
            wid = cur.lastrowid
            self.conn.executemany(
                "INSERT INTO route_points(walk_id, seq, lat, lon, accuracy, ts) VALUES(?,?,?,?,?,?)",
                [(wid, i, p.lat, p.lon, p.accuracy, p.ts) for i, p in enumerate(points)])
            if log_day:
                self.conn.execute(
                    "INSERT INTO activity_logs(goal_id, log_date, value, note, created_at) VALUES(?,?,?,?,?)",
                    (steps_goal_id, log_day.isoformat(), float(steps), f"walk:{wid}", datetime.now().isoformat()))
        return wid

    @_locked
    def list_walks(self, limit: int = 20) -> list:
        rows = self.conn.execute("SELECT * FROM walks ORDER BY started_at DESC, id DESC LIMIT ?", (int(limit),))
        return [{"id": r["id"], "started_at": datetime.fromisoformat(r["started_at"]),
                 "ended_at": datetime.fromisoformat(r["ended_at"]), "steps": r["steps"],
                 "distance_m": r["distance_m"], "duration_s": r["duration_s"], "source": r["source"]}
                for r in rows]

    @_locked
    def get_walk_points(self, walk_id: int) -> list:
        rows = self.conn.execute(
            "SELECT lat, lon, accuracy, ts FROM route_points WHERE walk_id=? ORDER BY seq", (walk_id,))
        return [dict(r) for r in rows]

    @_locked
    def delete_walk(self, walk_id: int) -> None:
        """Удаляет прогулку и маршрут. Записи о шагах в целях остаются (это история активности)."""
        with self.conn:
            self.conn.execute("DELETE FROM walks WHERE id=?", (walk_id,))

    # ---------- для резервных копий ----------
    @_locked
    def export_rows(self):
        goals = [dict(r) for r in self.conn.execute("SELECT * FROM goals ORDER BY id")]
        logs = [dict(r) for r in self.conn.execute(
            "SELECT id, goal_id, log_date, value, note, created_at FROM activity_logs ORDER BY id")]
        return goals, logs

    @_locked
    def export_extra(self) -> dict:
        q = self.conn.execute
        return {
            "walks": [dict(r) for r in q("SELECT * FROM walks ORDER BY id")],
            "route_points": [dict(r) for r in q(
                "SELECT id, walk_id, seq, lat, lon, accuracy, ts FROM route_points ORDER BY id")],
            "settings": {r["key"]: r["value"] for r in q("SELECT key, value FROM settings")
                         if not r["key"].startswith(("pedo_",) + DEVICE_PREFIXES)},   # служебное/секретное не копируем
            "rest_days": [dict(r) for r in q("SELECT * FROM rest_days ORDER BY day")],
            "planned_sessions": [dict(r) for r in q("SELECT * FROM planned_sessions ORDER BY id")],
            "medications": [dict(r) for r in q("SELECT * FROM medications ORDER BY id")],
            "medication_times": [dict(r) for r in q("SELECT * FROM medication_times ORDER BY id")],
            "daily_steps": [dict(r) for r in q("SELECT * FROM daily_steps ORDER BY day")],
        }

    @_locked
    def replace_all(self, goals: list, logs: list, walks=None, points=None, settings=None,
                    meds=None, med_times=None, daily_steps=None, rest_days=None, sessions=None) -> None:
        """Атомарная замена данных. Всё, чего нет в копии (None), очищается; settings=None -> не трогаются."""
        walks, points, meds = walks or [], points or [], meds or []
        med_times, daily_steps = med_times or [], daily_steps or []
        rest_days, sessions = rest_days or [], sessions or []
        with self.conn:
            for table in ("route_points", "walks", "activity_logs", "goals", "medication_times",
                          "medications", "daily_steps", "rest_days", "planned_sessions"):
                self.conn.execute(f"DELETE FROM {table}")
            self.conn.executemany(
                "INSERT INTO goals(id,name,daily_target,unit,created_on,archived) VALUES(?,?,?,?,?,?)",
                [(g["id"], g["name"], g["daily_target"], g["unit"], g["created_on"],
                  int(g.get("archived", 0))) for g in goals])
            self.conn.executemany(
                "INSERT INTO activity_logs(id,goal_id,log_date,value,note,created_at) VALUES(?,?,?,?,?,?)",
                [(l["id"], l["goal_id"], l["log_date"], l["value"], l.get("note", ""),
                  l.get("created_at", "")) for l in logs])
            self.conn.executemany(
                "INSERT INTO walks(id,started_at,ended_at,steps,distance_m,duration_s,source) VALUES(?,?,?,?,?,?,?)",
                [(w["id"], w["started_at"], w["ended_at"], w["steps"], w["distance_m"], w["duration_s"],
                  w["source"]) for w in walks])
            self.conn.executemany(
                "INSERT INTO route_points(id,walk_id,seq,lat,lon,accuracy,ts) VALUES(?,?,?,?,?,?,?)",
                [(p["id"], p["walk_id"], p["seq"], p["lat"], p["lon"], p.get("accuracy"), p["ts"])
                 for p in points])
            self.conn.executemany(
                "INSERT INTO medications(id,name,dose,days_mask,active) VALUES(?,?,?,?,?)",
                [(m["id"], m["name"], m.get("dose", ""), m["days_mask"], int(m.get("active", 1))) for m in meds])
            self.conn.executemany(
                "INSERT INTO medication_times(id,medication_id,at) VALUES(?,?,?)",
                [(t["id"], t["medication_id"], t["at"]) for t in med_times])
            self.conn.executemany(
                "INSERT INTO daily_steps(day,steps,estimated) VALUES(?,?,?)",
                [(d["day"], d["steps"], int(d.get("estimated", 0))) for d in daily_steps])
            self.conn.executemany("INSERT INTO rest_days(day,reason) VALUES(?,?)",
                                  [(d["day"], d.get("reason", "rest")) for d in rest_days])
            self.conn.executemany("INSERT INTO planned_sessions(id,kind,title,when_at,done) VALUES(?,?,?,?,?)",
                                  [(x["id"], x["kind"], x["title"], x["when_at"], int(x.get("done", 0))) for x in sessions])
            if settings is not None:
                # ключи телефона (секреты, согласия) сохраняем; всё остальное заменяем данными из копии
                keep = " AND ".join(f"key NOT LIKE '{p}%'" for p in DEVICE_PREFIXES)
                self.conn.execute(f"DELETE FROM settings WHERE {keep}")
                self.conn.executemany("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",
                                      [(k, v) for k, v in settings.items() if not k.startswith(DEVICE_PREFIXES)])
                self.conn.execute("DELETE FROM settings WHERE key LIKE 'pedo!_%' ESCAPE '!'")   # шагомер — начинаем заново

    # ---------- лекарства ----------
    @_locked
    def list_medications(self) -> list:
        times: dict = {}
        for r in self.conn.execute("SELECT medication_id, at FROM medication_times ORDER BY at"):
            times.setdefault(r["medication_id"], []).append(r["at"])
        return [meds_mod.Medication(r["id"], r["name"], r["dose"], tuple(times.get(r["id"], ())),
                                    r["days_mask"], bool(r["active"]))
                for r in self.conn.execute("SELECT * FROM medications ORDER BY id")]

    @_locked
    def add_medication(self, name, dose, times, days_mask=meds_mod.ALL_DAYS) -> int:
        name, dose, times, mask = meds_mod.validate_medication(name, dose, times, days_mask)
        with self.conn:
            mid = self.conn.execute("INSERT INTO medications(name, dose, days_mask) VALUES(?,?,?)",
                                    (name, dose, mask)).lastrowid
            self.conn.executemany("INSERT INTO medication_times(medication_id, at) VALUES(?,?)",
                                  [(mid, t) for t in times])
        return mid

    @_locked
    def update_medication(self, med_id: int, name, dose, times, days_mask=meds_mod.ALL_DAYS) -> None:
        name, dose, times, mask = meds_mod.validate_medication(name, dose, times, days_mask)
        if not self.conn.execute("SELECT 1 FROM medications WHERE id=?", (med_id,)).fetchone():
            raise ValidationError("Лекарство не найдено")
        with self.conn:
            self.conn.execute("UPDATE medications SET name=?, dose=?, days_mask=? WHERE id=?",
                              (name, dose, mask, med_id))
            self.conn.execute("DELETE FROM medication_times WHERE medication_id=?", (med_id,))
            self.conn.executemany("INSERT INTO medication_times(medication_id, at) VALUES(?,?)",
                                  [(med_id, t) for t in times])

    @_locked
    def set_medication_active(self, med_id: int, active: bool) -> None:
        with self.conn:
            self.conn.execute("UPDATE medications SET active=? WHERE id=?", (int(bool(active)), med_id))

    @_locked
    def delete_medication(self, med_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM medications WHERE id=?", (med_id,))

    # ---------- режим болезни / дни отдыха ----------
    @_locked
    def sick_since(self):
        v = self.get_setting("sick_since")
        try:
            return date.fromisoformat(v) if v else None
        except ValueError:
            return None

    @_locked
    def start_sick(self, today: date) -> None:
        if self.sick_since() is None:
            self.set_setting("sick_since", today.isoformat())

    def _sick_range(self, since: date, today: date) -> list:
        last = min(today, since + timedelta(days=MAX_SICK_DAYS - 1))
        return [since + timedelta(days=i) for i in range((last - since).days + 1)] if last >= since else []

    @_locked
    def end_sick(self, today: date) -> int:
        """Выздоровление: дни болезни сохраняются как дни отдыха (серия не рвётся). Возвращает число дней."""
        since = self.sick_since()
        if since is None:
            return 0
        days = self._sick_range(since, today)
        with self.conn:
            self.conn.executemany("INSERT OR IGNORE INTO rest_days(day, reason) VALUES(?, 'sick')",
                                  [(d.isoformat(),) for d in days])
            self.conn.execute("DELETE FROM settings WHERE key='sick_since'")
        return len(days)

    @_locked
    def add_rest_day(self, day: date, today: date, reason: str = "rest") -> None:
        if day > today:
            raise ValidationError("День отдыха нельзя отметить заранее")
        if (today - day).days > 60:
            raise ValidationError("День отдыха можно отметить не старше 60 дней назад")
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO rest_days(day, reason) VALUES(?,?)", (day.isoformat(), (reason or "rest")[:30]))

    @_locked
    def remove_rest_day(self, day: date) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM rest_days WHERE day=?", (day.isoformat(),))

    @_locked
    def effective_rest_days(self, today: date) -> set:
        days = {date.fromisoformat(r["day"]) for r in self.conn.execute("SELECT day FROM rest_days")}
        since = self.sick_since()
        if since is not None:
            days.update(self._sick_range(since, today))
        return days

    # ---------- запланированные занятия (напр. растяжка в день, когда самочувствие хорошее) ----------
    @_locked
    def add_planned_session(self, kind, title, when: datetime, now: datetime) -> int:
        kind, title, when = workouts.validate_planned(kind, title, when, now)
        with self.conn:
            return self.conn.execute("INSERT INTO planned_sessions(kind, title, when_at) VALUES(?,?,?)",
                                     (kind, title, when.isoformat())).lastrowid

    @_locked
    def list_planned_sessions(self, include_done: bool = False) -> list:
        q = "SELECT * FROM planned_sessions" + ("" if include_done else " WHERE done=0") + " ORDER BY when_at"
        return [workouts.PlannedSession(r["id"], r["kind"], r["title"], datetime.fromisoformat(r["when_at"]), bool(r["done"]))
                for r in self.conn.execute(q)]

    @_locked
    def mark_session_done(self, session_id: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE planned_sessions SET done=1 WHERE id=?", (session_id,))

    @_locked
    def delete_planned_session(self, session_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM planned_sessions WHERE id=?", (session_id,))

    # ---------- шаги за весь день (аппаратный счётчик) ----------
    @_locked
    def record_pedometer_sample(self, counter: int, now: datetime, steps_goal_id=None):
        """Принимает показание шагомера; прирост по дням пишет в daily_steps и (если задана цель) в её записи."""
        new = pedometer.Sample(now, counter)
        prev = None
        ts, c = self.get_setting("pedo_ts"), self.get_setting("pedo_counter")
        if ts is not None and c is not None:
            try:
                prev = pedometer.Sample(datetime.fromisoformat(ts), int(c))
            except ValueError:
                prev = None                      # повреждённое состояние -> начинаем заново
        upd = pedometer.apply_sample(prev, new)  # бросит ValidationError до любых изменений
        if not upd.accepted:
            return upd
        goal_ok = steps_goal_id is not None and self.get_goal(steps_goal_id) is not None
        est = int(len(upd.increments) > 1 or upd.reboot or upd.clamped)
        with self.conn:
            for day, n in upd.increments.items():
                self.conn.execute(
                    "INSERT INTO daily_steps(day, steps, estimated) VALUES(?,?,?) "
                    "ON CONFLICT(day) DO UPDATE SET steps = steps + excluded.steps, "
                    "estimated = MAX(estimated, excluded.estimated)", (day.isoformat(), n, est))
                if goal_ok:
                    total = self.conn.execute("SELECT steps FROM daily_steps WHERE day=?",
                                              (day.isoformat(),)).fetchone()["steps"]
                    self.conn.execute("DELETE FROM activity_logs WHERE goal_id=? AND log_date=? AND note='pedometer'",
                                      (steps_goal_id, day.isoformat()))
                    if total > 0:
                        self.conn.execute(
                            "INSERT INTO activity_logs(goal_id, log_date, value, note, created_at) VALUES(?,?,?,?,?)",
                            (steps_goal_id, day.isoformat(), float(total), "pedometer", now.isoformat()))
            for k, v in (("pedo_ts", now.isoformat()), ("pedo_counter", str(counter))):
                self.conn.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
        return upd

    @_locked
    def get_daily_steps(self, day: date) -> int:
        r = self.conn.execute("SELECT steps FROM daily_steps WHERE day=?", (day.isoformat(),)).fetchone()
        return r["steps"] if r else 0
