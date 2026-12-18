import json
import logging
import sys
import time
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Histogram,
    generate_latest,
)
from pydantic import BaseModel

from config import settings


# ---------- структурированные логи (JSON) ----------
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "event": record.getMessage(),
        }
        entry.update(getattr(record, "fields", {}))
        return json.dumps(entry, ensure_ascii=False)


logger = logging.getLogger("guestbook")
logger.setLevel(logging.INFO)
logger.propagate = False
if not logger.handlers:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)


def log(event: str, level: int = logging.INFO, **fields):
    logger.log(level, event, extra={"fields": fields})


# ---------- RED-метрики ----------
REQUESTS = Counter(
    "http_requests_total",
    "Количество HTTP-запросов",
    ["method", "path", "status"],
)
LATENCY = Histogram(
    "http_request_duration_seconds",
    "Задержка HTTP-запросов в секундах",
    ["method", "path"],
)


def connect():
    return psycopg.connect(settings.database_url, connect_timeout=2)


@asynccontextmanager
async def lifespan(app: FastAPI):
    with connect() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS messages ("
            "id SERIAL PRIMARY KEY, author TEXT, text TEXT)"
        )
    log("startup", env=settings.app_env)
    yield


app = FastAPI(lifespan=lifespan)


@app.middleware("http")
async def observe(request: Request, call_next):
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception as exc:  # noqa: BLE001
        log("unhandled_error", logging.ERROR, error=type(exc).__name__)
        response = JSONResponse({"detail": "Internal Server Error"}, status_code=500)

    duration = time.perf_counter() - start
    route = request.scope.get("route")
    # шаблон пути, а не реальный URL: иначе лавина уникальных лейблов
    path = route.path if route else "unmatched"

    if path != "/metrics":
        REQUESTS.labels(request.method, path, str(response.status_code)).inc()
        LATENCY.labels(request.method, path).observe(duration)
        log(
            "request",
            method=request.method,
            path=path,
            status=response.status_code,
            duration_ms=round(duration * 1000, 2),
        )
    return response


class Message(BaseModel):
    author: str
    text: str


@app.get("/")
def index():
    return {"message": settings.greeting}


@app.get("/health")
def health():
    """Liveness: процесс жив. Базу не трогаем, это должно быть дёшево."""
    return {"status": "ok"}


@app.get("/ready")
def ready():
    """Readiness: готов ли сервис обслуживать запросы (нужна база)."""
    try:
        with connect() as conn:
            conn.execute("SELECT 1")
    except Exception as exc:  # noqa: BLE001
        log("not_ready", logging.WARNING, error=type(exc).__name__)
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return {"status": "ready"}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/alerts/webhook")
def alerts_webhook(payload: dict):
    """Приёмник вебхуков Alertmanager: пишет каждый алерт в лог."""
    for alert in payload.get("alerts", []):
        labels = alert.get("labels", {})
        log(
            "alert_received",
            logging.WARNING,
            alertname=labels.get("alertname"),
            severity=labels.get("severity"),
            status=alert.get("status"),
        )
    return {"ok": True}


@app.get("/messages")
def list_messages():
    with connect() as conn:
        rows = conn.execute(
            "SELECT author, text FROM messages ORDER BY id DESC"
        ).fetchall()
    return [{"author": author, "text": text} for author, text in rows]


@app.post("/messages")
def add_message(message: Message):
    with connect() as conn:
        conn.execute(
            "INSERT INTO messages (author, text) VALUES (%s, %s)",
            (message.author, message.text),
        )
    return {"ok": True}
