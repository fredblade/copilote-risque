"""JSON logs and Prometheus metrics. Logs carry identifiers, never transaction contents."""

import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from prometheus_client import CollectorRegistry, Counter, Histogram

log = logging.getLogger("copilote.api")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger("copilote")
    root.handlers = [handler]
    root.setLevel(logging.INFO)


class Metrics:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.requests = Counter(
            "http_requests_total", "Requests", ["route", "status"], registry=self.registry
        )
        self.latency = Histogram(
            "http_request_seconds", "Latency", ["route"], registry=self.registry
        )
        self.scores = Histogram(
            "fraud_score",
            "Predicted fraud probability",
            buckets=(0.001, 0.01, 0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 1.0),
            registry=self.registry,
        )
        self.investigations = Counter(
            "investigations_total", "Agent runs", ["outcome"], registry=self.registry
        )


def instrument(app: FastAPI, metrics: Metrics) -> None:
    @app.middleware("http")
    async def observe(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = uuid.uuid4().hex[:12]
        start = time.perf_counter()
        response = await call_next(request)
        elapsed = time.perf_counter() - start
        # The route template, not the raw path, keeps metric cardinality bounded.
        route = getattr(request.scope.get("route"), "path", "unmatched")
        metrics.requests.labels(route, str(response.status_code)).inc()
        metrics.latency.labels(route).observe(elapsed)
        response.headers["X-Request-ID"] = request_id
        log.info(
            "request id=%s method=%s route=%s status=%d ms=%.1f",
            request_id, request.method, route, response.status_code, elapsed * 1000,
        )  # fmt: skip
        return response
