"""
Celery application configuration for async background jobs.
Used for document ingestion, embedding generation, and index updates.
"""
from celery import Celery
from app.core.config import settings

celery_app = Celery(
    "rag_platform",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=[
        "app.ingestion.jobs",
    ],
)

celery_app.conf.update(
    # Serialization
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,

    # Routing
    task_routes={
        "app.ingestion.jobs.ingest_document": {"queue": "ingestion"},
        "app.ingestion.jobs.reindex_document": {"queue": "ingestion"},
        "app.ingestion.jobs.delete_document_index": {"queue": "ingestion"},
    },

    # Retry policy
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_max_retries=3,
    task_default_retry_delay=60,  # 60 seconds

    # Result expiry
    result_expires=86400,  # 24 hours

    # Worker
    worker_prefetch_multiplier=1,  # one task at a time for memory-heavy embedding
    worker_max_tasks_per_child=50,  # restart worker after 50 tasks (prevents memory leak)

    # Beat scheduler (for periodic tasks)
    beat_schedule={},
)
