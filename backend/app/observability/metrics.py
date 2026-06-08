"""
OpenTelemetry and Prometheus observability setup.
"""

from prometheus_client import (
    Counter,
    Histogram,
    Gauge,
    generate_latest,
    CONTENT_TYPE_LATEST,
)
from fastapi import FastAPI, APIRouter
from fastapi.responses import Response
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# ── Prometheus metrics ────────────────────────────────────────────────────────
rag_query_latency = Histogram(
    "rag_query_latency_seconds",
    "End-to-end query latency",
    buckets=[0.1, 0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 10.0],
    labelnames=["model", "grounded"],
)

rag_retrieval_recall = Gauge(
    "rag_retrieval_recall_at_5",
    "Latest recall@5 from eval run",
)

rag_tokens_used = Counter(
    "rag_tokens_total",
    "Total tokens used",
    labelnames=["provider", "model", "type"],  # type: prompt|completion
)

rag_cost_usd = Counter(
    "rag_cost_usd_total",
    "Total USD cost of LLM calls",
    labelnames=["provider", "model"],
)

rag_query_total = Counter(
    "rag_query_total",
    "Total queries processed",
    labelnames=["grounded", "insufficient", "blocked"],
)

rag_ingestion_chunks = Counter(
    "rag_ingestion_chunks_total",
    "Total chunks ingested",
    labelnames=["file_type", "tenant_id"],
)

rag_ingestion_errors = Counter(
    "rag_ingestion_errors_total",
    "Document ingestion failures",
    labelnames=["error_type"],
)

rag_active_documents = Gauge(
    "rag_active_documents_total",
    "Total active documents in the corpus",
    labelnames=["tenant_id"],
)

# ── Prometheus metrics endpoint ───────────────────────────────────────────────
prometheus_router = APIRouter()


@prometheus_router.get("/metrics")
async def metrics():
    """Expose Prometheus metrics."""
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


# ── OpenTelemetry setup ───────────────────────────────────────────────────────
def setup_telemetry(app: FastAPI) -> None:
    """Initialize OpenTelemetry instrumentation."""
    if not settings.otel_exporter_otlp_endpoint:
        logger.info("OTel endpoint not configured — skipping OTel setup")
        return

    try:
        from opentelemetry import trace
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
            OTLPSpanExporter,
        )
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

        provider = TracerProvider()
        exporter = OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint)
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)

        FastAPIInstrumentor.instrument_app(app)
        SQLAlchemyInstrumentor().instrument()

        logger.info(
            "OpenTelemetry initialized", endpoint=settings.otel_exporter_otlp_endpoint
        )
    except ImportError as e:
        logger.warning("OTel packages not available", error=str(e))
    except Exception as e:
        logger.error("Failed to initialize OTel", error=str(e))
