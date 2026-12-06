"""Прокси между приложением и Anthropic: секретный ключ Anthropic живёт ТОЛЬКО на сервере.

Приложение отправляет тот же запрос /v1/messages, но с «токеном приложения» в заголовке x-api-key.
Прокси проверяет токен, ограничивает размер/модель/число запросов и пересылает запрос с настоящим ключом.
Содержимое запросов не логируется (это данные о здоровье).

Запуск:  ANTHROPIC_API_KEY=... APP_TOKENS=tok1,tok2 python server/proxy.py   (за HTTPS-обратным прокси!)
"""
from __future__ import annotations

import hmac
import json
import os
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UPSTREAM = "https://api.anthropic.com/v1/messages"
ALLOWED_KEYS = {"model", "max_tokens", "system", "messages", "tools", "tool_choice"}


@dataclass
class Config:
    api_key: str
    app_tokens: frozenset
    upstream_url: str = UPSTREAM
    allowed_models: frozenset = frozenset({"claude-haiku-5-5", "claude-sonnet-5-5"})
    max_body: int = 64_000
    max_tokens_cap: int = 1000
    max_messages: int = 60
    rate_limit: int = 30            # запросов
    rate_window: float = 3600.0     # за окно, секунд
    timeout: float = 45.0


class RateLimiter:
    def __init__(self, limit: int, window: float, clock=time.monotonic):
        self.limit, self.window, self.clock = limit, window, clock
        self._hits: dict = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self.clock()
        with self._lock:
            hits = [t for t in self._hits.get(key, []) if now - t < self.window]
            if len(hits) >= self.limit:
                self._hits[key] = hits
                return False
            hits.append(now)
            self._hits[key] = hits
            return True


def check_request(cfg: Config, body: dict) -> tuple:
    """-> (ok, status, message). Не доверяем клиенту: ограничиваем модель, токены, ключи запроса."""
    if not isinstance(body, dict) or set(body) - ALLOWED_KEYS:
        return False, 400, "unsupported fields"
    if body.get("model") not in cfg.allowed_models:
        return False, 400, "model not allowed"
    msgs = body.get("messages")
    if not isinstance(msgs, list) or not 1 <= len(msgs) <= cfg.max_messages:
        return False, 400, "bad messages"
    mt = body.get("max_tokens")
    if isinstance(mt, bool) or not isinstance(mt, int) or mt < 1:
        return False, 400, "bad max_tokens"
    body["max_tokens"] = min(mt, cfg.max_tokens_cap)
    return True, 200, ""


def make_handler(cfg: Config, limiter: RateLimiter, opener=urllib.request.urlopen):
    class Handler(BaseHTTPRequestHandler):
        server_version = "habit-proxy/1.0"

        def log_message(self, *a):            # не пишем ни запросы, ни заголовки
            pass

        def _send(self, status: int, payload: bytes, ctype="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def _err(self, status: int, msg: str):
            self._send(status, json.dumps({"error": {"type": "proxy_error", "message": msg}}).encode())

        def do_GET(self):
            if self.path == "/health":
                self._send(200, b'{"ok":true}')
            else:
                self._err(404, "not found")

        def do_POST(self):
            if self.path != "/v1/messages":
                return self._err(404, "not found")
            token = self.headers.get("x-api-key", "")
            if not any(hmac.compare_digest(token.encode(), t.encode()) for t in cfg.app_tokens):
                return self._err(401, "invalid token")
            if not limiter.allow(token):
                return self._err(429, "rate limit")
            try:
                n = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self._err(411, "length required")
            if n <= 0 or n > cfg.max_body:
                return self._err(413, "body too large")
            try:
                body = json.loads(self.rfile.read(n))
            except ValueError:
                return self._err(400, "invalid json")
            ok, status, msg = check_request(cfg, body)
            if not ok:
                return self._err(status, msg)
            req = urllib.request.Request(cfg.upstream_url, data=json.dumps(body).encode(), method="POST", headers={
                "content-type": "application/json", "x-api-key": cfg.api_key, "anthropic-version": "2023-06-01"})
            try:
                with opener(req, timeout=cfg.timeout) as r:
                    self._send(r.status, r.read(400_000))
            except urllib.error.HTTPError as e:
                self._send(e.code, e.read(400_000))
            except (urllib.error.URLError, TimeoutError, OSError):
                self._err(502, "upstream unavailable")
    return Handler


def make_server(cfg: Config, host="127.0.0.1", port=8080, limiter=None) -> ThreadingHTTPServer:
    limiter = limiter or RateLimiter(cfg.rate_limit, cfg.rate_window)
    return ThreadingHTTPServer((host, port), make_handler(cfg, limiter))


if __name__ == "__main__":
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    tokens = frozenset(t.strip() for t in os.environ.get("APP_TOKENS", "").split(",") if t.strip())
    if not key or not tokens:
        raise SystemExit("Задайте ANTHROPIC_API_KEY и APP_TOKENS")
    srv = make_server(Config(key, tokens), os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8080")))
    print("Прокси запущен. Ставьте его за HTTPS (nginx/Caddy).")
    srv.serve_forever()
