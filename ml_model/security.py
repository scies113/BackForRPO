"""
Модуль прикладной информационной безопасности (СИБ) для FastAPI ML-сервиса.

Реализует первый прикладной эшелон защиты ML API без изменения логики модели:
1. Аутентификация по заголовку X-API-Key (constant-time сравнение через hmac.compare_digest).
2. In-memory Rate Limiting (скользящее окно, защита от Model Extraction и DoS).
3. Структурированное журналирование событий безопасности в файл security_audit.log
   без записи секретов (API-ключ логируется только в виде короткого SHA-256 отпечатка).
4. Защитные HTTP-заголовки (nosniff, DENY, no-store).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Deque, Dict, Iterable, Optional, Set, Tuple

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

DEFAULT_LOCAL_API_KEY = "dev-ml-api-key-local"
API_KEY_HEADER = "X-API-Key"
DEFAULT_EXEMPT_PATHS = frozenset({"/health"})
_CONTROL_CHARS_RE = re.compile(r"[\r\n\x00-\x1f\x7f]+")


def sanitize_log_value(value: object, max_len: int = 160) -> str:
    """Удаляет управляющие символы для защиты от Log Injection."""
    text = str(value or "")
    cleaned = _CONTROL_CHARS_RE.sub(" ", text).strip()
    return cleaned[:max_len]


def key_fingerprint(raw_key: Optional[str]) -> str:
    """Возвращает необратимый короткий отпечаток API-ключа (без утечки секрета)."""
    if not raw_key:
        return "anonymous"
    digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:12]
    return f"key:{digest}"


def _parse_int_env(name: str, default: int, minimum: int = 1) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
        return value if value >= minimum else default
    except ValueError:
        return default


def _parse_api_keys() -> Tuple[str, ...]:
    multi = os.getenv("ML_API_KEYS", "").strip()
    if multi:
        keys = tuple(k.strip() for k in multi.split(",") if k.strip())
        if keys:
            return keys
    single = os.getenv("ML_API_KEY", "").strip()
    return (single or DEFAULT_LOCAL_API_KEY,)


def _parse_allowed_origins() -> Tuple[str, ...]:
    raw = os.getenv("ML_ALLOWED_ORIGINS", "").strip()
    if not raw:
        return ()
    return tuple(origin.strip() for origin in raw.split(",") if origin.strip())


@dataclass(frozen=True)
class SecurityConfig:
    """Конфигурация прикладного контура безопасности ML-сервиса."""

    api_keys: Tuple[str, ...] = field(default_factory=_parse_api_keys)
    rate_limit_requests: int = field(
        default_factory=lambda: _parse_int_env("ML_RATE_LIMIT_REQUESTS", 30, minimum=1)
    )
    rate_limit_window_sec: int = field(
        default_factory=lambda: _parse_int_env("ML_RATE_LIMIT_WINDOW_SEC", 60, minimum=1)
    )
    max_tracked_clients: int = 10_000
    audit_log_path: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "ML_AUDIT_LOG_PATH",
                str(Path(__file__).resolve().parent / "security_audit.log"),
            )
        )
    )
    exempt_paths: Set[str] = field(default_factory=lambda: set(DEFAULT_EXEMPT_PATHS))
    allowed_origins: Tuple[str, ...] = field(default_factory=_parse_allowed_origins)

    @classmethod
    def from_env(cls) -> "SecurityConfig":
        """Перечитывает конфигурацию из текущих переменных окружения."""
        return cls(
            api_keys=_parse_api_keys(),
            rate_limit_requests=_parse_int_env("ML_RATE_LIMIT_REQUESTS", 30, minimum=1),
            rate_limit_window_sec=_parse_int_env("ML_RATE_LIMIT_WINDOW_SEC", 60, minimum=1),
            audit_log_path=Path(
                os.getenv(
                    "ML_AUDIT_LOG_PATH",
                    str(Path(__file__).resolve().parent / "security_audit.log"),
                )
            ),
            exempt_paths=set(DEFAULT_EXEMPT_PATHS),
            allowed_origins=_parse_allowed_origins(),
        )


class InMemoryRateLimiter:
    """Потокобезопасный ограничитель частоты запросов (Sliding Window)."""

    def __init__(
        self,
        max_requests: int = 30,
        window_seconds: int = 60,
        max_clients: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_requests = max(1, int(max_requests))
        self.window_seconds = max(1, int(window_seconds))
        self.max_clients = max(100, int(max_clients))
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: Dict[str, Deque[float]] = {}
        self._last_prune = self._clock()

    def _prune_locked(self, now: float) -> None:
        if now - self._last_prune < self.window_seconds:
            return
        self._last_prune = now
        cutoff = now - self.window_seconds
        stale = [k for k, q in self._buckets.items() if not q or q[-1] <= cutoff]
        for k in stale:
            del self._buckets[k]

    def allow(self, client_key: str) -> Tuple[bool, int]:
        """Проверяет, разрешён ли запрос. Возвращает (allowed, retry_after_sec)."""
        now = self._clock()
        cutoff = now - self.window_seconds

        with self._lock:
            self._prune_locked(now)
            q = self._buckets.get(client_key)
            if q is None:
                if len(self._buckets) >= self.max_clients:
                    return False, max(1, self.window_seconds)
                q = deque()
                self._buckets[client_key] = q

            while q and q[0] <= cutoff:
                q.popleft()

            if len(q) >= self.max_requests:
                retry_after = max(1, int((q[0] + self.window_seconds) - now) + 1)
                return False, retry_after

            q.append(now)
            return True, 0

    def reset(self) -> None:
        """Сбрасывает счётчики лимитера (удобно для модульных тестов)."""
        with self._lock:
            self._buckets.clear()


class SecurityAuditLogger:
    """Потокобезопасный журнал событий информационной безопасности (JSON Lines)."""

    def __init__(self, log_path: Path) -> None:
        self.log_path = Path(log_path)
        self._lock = threading.Lock()

    def log_event(
        self,
        *,
        event: str,
        client_ip: str,
        client_id: str,
        method: str,
        endpoint: str,
        status_code: int,
        duration_ms: float = 0.0,
        detail: str = "",
    ) -> None:
        """Записывает событие безопасности в security_audit.log без секретов."""
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": sanitize_log_value(event, 48),
            "client_ip": sanitize_log_value(client_ip, 64),
            "client_id": sanitize_log_value(client_id, 32),
            "method": sanitize_log_value(method, 16),
            "endpoint": sanitize_log_value(endpoint, 160),
            "status_code": int(status_code),
            "duration_ms": round(float(duration_ms), 2),
        }
        if detail:
            record["detail"] = sanitize_log_value(detail, 160)

        line = json.dumps(record, ensure_ascii=False)
        with self._lock:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")


def verify_api_key(provided_key: Optional[str], valid_keys: Iterable[str]) -> bool:
    """Сверяет API-ключ в постоянном времени для защиты от timing-атак."""
    if not provided_key:
        return False
    matched = False
    for expected in valid_keys:
        if expected and hmac.compare_digest(provided_key, expected):
            matched = True
    return matched


def extract_client_ip(request: Request) -> str:
    """Извлекает IP-адрес клиента из соединения."""
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _apply_security_headers(headers) -> None:
    headers["X-Content-Type-Options"] = "nosniff"
    headers["X-Frame-Options"] = "DENY"
    headers["Cache-Control"] = "no-store"
    headers["Referrer-Policy"] = "strict-origin-when-cross-origin"


def install_security(app: FastAPI, config: Optional[SecurityConfig] = None) -> dict:
    """Подключает контур СИБ (CORS, X-API-Key, Rate Limiting, Audit Log) к FastAPI."""
    cfg = config or SecurityConfig.from_env()
    limiter = InMemoryRateLimiter(
        max_requests=cfg.rate_limit_requests,
        window_seconds=cfg.rate_limit_window_sec,
        max_clients=cfg.max_tracked_clients,
    )
    audit = SecurityAuditLogger(cfg.audit_log_path)

    @app.middleware("http")
    async def sib_security_middleware(request: Request, call_next):
        started = time.perf_counter()
        path = request.url.path
        method = request.method
        client_ip = extract_client_ip(request)

        # Проба /health не требует ключа для совместимости с Docker HEALTHCHECK.
        if path in cfg.exempt_paths:
            response = await call_next(request)
            _apply_security_headers(response.headers)
            return response

        # 1. Аутентификация по X-API-Key
        raw_key = request.headers.get(API_KEY_HEADER)
        if not verify_api_key(raw_key, cfg.api_keys):
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            audit.log_event(
                event="AUTH_FAILED",
                client_ip=client_ip,
                client_id="anonymous" if not raw_key else "invalid_key",
                method=method,
                endpoint=path,
                status_code=403,
                duration_ms=elapsed_ms,
                detail="missing_or_invalid_api_key",
            )
            resp = JSONResponse(
                status_code=403,
                content={"detail": "Доступ запрещён: отсутствует или неверен заголовок X-API-Key"},
            )
            _apply_security_headers(resp.headers)
            return resp

        client_id = key_fingerprint(raw_key)

        # 2. Ограничение частоты запросов (Anti-Extraction / Anti-DoS)
        allowed, retry_after = limiter.allow(f"{client_ip}:{client_id}")
        if not allowed:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            audit.log_event(
                event="RATE_LIMIT_EXCEEDED",
                client_ip=client_ip,
                client_id=client_id,
                method=method,
                endpoint=path,
                status_code=429,
                duration_ms=elapsed_ms,
                detail=f"retry_after={retry_after}s",
            )
            resp = JSONResponse(
                status_code=429,
                content={"detail": "Превышен лимит частоты запросов к ML API"},
                headers={"Retry-After": str(retry_after)},
            )
            _apply_security_headers(resp.headers)
            return resp

        # 3. Передача запроса обработчику и аудит итогового статуса
        response = await call_next(request)
        _apply_security_headers(response.headers)
        elapsed_ms = (time.perf_counter() - started) * 1000.0

        event_name = (
            "VALIDATION_FAILED"
            if response.status_code in (400, 422)
            else "REQUEST_PROCESSED"
        )
        audit.log_event(
            event=event_name,
            client_ip=client_ip,
            client_id=client_id,
            method=method,
            endpoint=path,
            status_code=response.status_code,
            duration_ms=elapsed_ms,
        )
        return response

    if cfg.allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(cfg.allowed_origins),
            allow_credentials=False,
            allow_methods=["GET", "POST"],
            allow_headers=["Content-Type", API_KEY_HEADER],
        )

    app.state.security_config = cfg
    app.state.rate_limiter = limiter
    app.state.audit_logger = audit
    return {"config": cfg, "limiter": limiter, "audit": audit}
