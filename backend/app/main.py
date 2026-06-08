"""
Enterprise RAG Platform — FastAPI Application Entry Point
"""

from contextlib import asynccontextmanager
import logging
import time
import uuid

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.db.database import init_db
from app.observability.telemetry import setup_telemetry
from app.observability.metrics import prometheus_router

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup and shutdown lifecycle manager."""
    logger.info("Starting RAG Platform API", version="1.0.0", env=settings.app_env)

    # Setup observability first
    setup_telemetry(app)

    # Initialize database (pgvector extension + tables)
    await init_db()
    logger.info("Database initialized successfully")

    # Initialize Qdrant collection
    from app.ingestion.indexer import QdrantClientCheck

    await QdrantClientCheck.ensure_index()
    logger.info("Qdrant collection ready")

    # Warm up reranker model (loads ~90MB model into memory)
    from app.retrieval.reranker import get_reranker

    get_reranker()
    logger.info("Reranker model loaded")

    yield

    # Shutdown
    logger.info("Shutting down RAG Platform API")
    from app.db.database import async_engine

    await async_engine.dispose()

    from app.core.cache import close_redis

    await close_redis()


def create_application() -> FastAPI:
    """Factory function to create the FastAPI application."""
    configure_logging()

    app = FastAPI(
        title=settings.app_name,
        description="Enterprise-grade RAG platform for engineering documentation",
        version="1.0.0",
        docs_url="/docs" if settings.debug else None,
        redoc_url="/redoc" if settings.debug else None,
        openapi_url="/openapi.json" if settings.debug else None,
        lifespan=lifespan,
    )

    # ── Middleware ────────────────────────────────────────────────
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )

    # ── Request ID + Latency middleware ───────────────────────────
    @app.middleware("http")
    async def request_middleware(request: Request, call_next) -> Response:
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        request.state.request_id = request_id
        request.state.start_time = time.perf_counter()

        response = await call_next(request)

        latency_ms = int((time.perf_counter() - request.state.start_time) * 1000)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Response-Time"] = f"{latency_ms}ms"

        logger.info(
            "Request completed",
            request_id=request_id,
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            latency_ms=latency_ms,
        )
        return response

    # ── Security headers middleware ───────────────────────────────
    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=()"
        if not settings.debug:
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )
        return response

    # ── Global exception handler ──────────────────────────────────
    @app.exception_handler(Exception)
    async def global_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "unknown")
        logger.error(
            "Unhandled exception",
            request_id=request_id,
            path=request.url.path,
            error=str(exc),
            exc_info=True,
        )
        return JSONResponse(
            status_code=500,
            content={
                "detail": "Internal server error",
                "request_id": request_id,
            },
        )

    # ── Routers ───────────────────────────────────────────────────
    from app.api.v1 import auth, documents, query, admin, debug, stream

    app.include_router(prometheus_router, prefix="", tags=["observability"])
    app.include_router(auth.router, prefix=settings.api_v1_prefix, tags=["auth"])
    app.include_router(
        documents.router, prefix=settings.api_v1_prefix, tags=["documents"]
    )
    app.include_router(query.router, prefix=settings.api_v1_prefix, tags=["query"])
    app.include_router(stream.router, prefix=settings.api_v1_prefix, tags=["stream"])
    app.include_router(admin.router, prefix=settings.api_v1_prefix, tags=["admin"])
    app.include_router(debug.router, prefix=settings.api_v1_prefix, tags=["debug"])

    # ── Health endpoints ──────────────────────────────────────────
    @app.get("/health", tags=["health"])
    async def health_check():
        return {"status": "healthy", "service": settings.app_name, "version": "1.0.0"}

    @app.get("/health/ready", tags=["health"])
    async def readiness_check():
        """Deep health check: verifies DB, ES, and Redis connectivity."""
        checks = {}
        overall = "healthy"

        # DB check
        try:
            from app.db.database import async_engine
            from sqlalchemy import text

            async with async_engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception as e:
            checks["database"] = f"error: {e}"
            overall = "degraded"

        # Redis check
        try:
            from app.celery_app import celery_app

            celery_app.backend.client.ping()
            checks["redis"] = "ok"
        except Exception as e:
            checks["redis"] = f"error: {e}"
            overall = "degraded"

        # Qdrant check
        try:
            from app.ingestion.indexer import QdrantClientCheck

            await QdrantClientCheck.ping()
            checks["qdrant"] = "ok"
        except Exception as e:
            checks["qdrant"] = f"error: {e}"
            overall = "degraded"

        status_code = 200 if overall == "healthy" else 503
        return JSONResponse(
            status_code=status_code,
            content={"status": overall, "checks": checks},
        )

    return app


app = create_application()
