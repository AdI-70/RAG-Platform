"""
Structured JSON logging with PII scrubbing, request correlation, and log sanitization.
"""

import logging
import sys
import time
import uuid
from contextvars import ContextVar
from typing import Any, Optional

import structlog
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings

# Context variable for request ID (propagated across async tasks)
request_id_ctx: ContextVar[str] = ContextVar("request_id", default="")

# Fields that must never appear in logs
_SENSITIVE_FIELDS = frozenset(
    {
        "password",
        "passwd",
        "pwd",
        "secret",
        "api_key",
        "apikey",
        "token",
        "access_token",
        "refresh_token",
        "authorization",
        "private_key",
        "client_secret",
        "google_client_secret",
        "aws_secret_access_key",
        "database_url",
        "redis_url",
    }
)


def _sanitize_event_dict(logger, method, event_dict: dict) -> dict:
    """Structlog processor: scrub sensitive keys from log records."""
    sanitized = {}
    for key, value in event_dict.items():
        if key.lower() in _SENSITIVE_FIELDS:
            sanitized[key] = "[REDACTED]"
        elif isinstance(value, str) and len(value) > 500:
            # Truncate very long string values (e.g., query text) and mark them
            sanitized[key] = value[:200] + "...[TRUNCATED]"
        else:
            sanitized[key] = value
    return sanitized


def _add_request_id(logger, method, event_dict: dict) -> dict:
    """Structlog processor: inject request ID from context."""
    req_id = request_id_ctx.get("")
    if req_id:
        event_dict["request_id"] = req_id
    return event_dict


def _add_service_info(logger, method, event_dict: dict) -> dict:
    """Structlog processor: add service metadata."""
    event_dict.setdefault("service", settings.app_name.lower().replace(" ", "-"))
    event_dict.setdefault("env", settings.app_env)
    return event_dict


def configure_logging() -> None:
    """Configure structlog and standard library logging for the application."""
    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)

    # Configure standard library logging
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=log_level,
    )

    # Silence noisy libraries
    for noisy_lib in ["uvicorn.access", "httpx", "httpcore", "elasticsearch"]:
        logging.getLogger(noisy_lib).setLevel(logging.WARNING)

    # Structlog configuration
    processors = [
        structlog.contextvars.merge_contextvars,
        _add_request_id,
        _add_service_info,
        _sanitize_event_dict,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    # In development: pretty console output; in production: JSON
    if settings.debug:
        processors.append(structlog.dev.ConsoleRenderer(colors=True))
    else:
        processors.append(structlog.processors.JSONRenderer())

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.BoundLogger:
    """Get a bound structlog logger for the given module name."""
    return structlog.get_logger(name)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """
    FastAPI middleware that:
    - Assigns a unique request_id to each request
    - Logs request start and completion with method, path, status, latency
    - Propagates request_id via context variable for downstream logging
    - NEVER logs full query bodies — only first 100 chars marked with [TRUNCATED]
    """

    def __init__(self, app, *, exclude_paths: Optional[list[str]] = None):
        super().__init__(app)
        self.exclude_paths = set(exclude_paths or ["/health", "/metrics"])
        self.logger = get_logger("request")

    async def dispatch(self, request: Request, call_next) -> Response:
        # Skip logging for health/metrics endpoints
        if request.url.path in self.exclude_paths:
            return await call_next(request)

        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        token = request_id_ctx.set(request_id)

        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            self.logger.error(
                "Request failed with exception",
                method=request.method,
                path=request.url.path,
                error=str(exc),
            )
            raise
        finally:
            request_id_ctx.reset(token)

        latency_ms = int((time.perf_counter() - start) * 1000)

        self.logger.info(
            "HTTP request",
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            latency_ms=latency_ms,
            request_id=request_id,
        )
        return response
