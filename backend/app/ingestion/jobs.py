"""
Celery background jobs for async document ingestion.
Orchestrates: parse → chunk → embed → index → validate → finalize
"""

import asyncio
import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from uuid import UUID

from celery import Task
from sqlalchemy import select, update

from app.celery_app import celery_app
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


def _get_sync_db():
    """Get a synchronous SQLAlchemy session for use inside Celery tasks."""
    from sqlalchemy.orm import Session
    from app.db.database import sync_engine

    return Session(sync_engine)


def _run_async(coro):
    """Run an async coroutine from sync Celery context."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


class IngestionTask(Task):
    """Base Celery task with DB session management."""

    abstract = True
    _db = None

    def get_db(self):
        if self._db is None or not self._db.is_active:
            self._db = _get_sync_db()
        return self._db

    def after_return(self, *args, **kwargs):
        if self._db:
            self._db.close()
            self._db = None


@celery_app.task(
    bind=True,
    base=IngestionTask,
    name="app.ingestion.jobs.ingest_document",
    max_retries=3,
    default_retry_delay=60,
    queue="ingestion",
)
def ingest_document(
    self,
    job_id: str,
    document_id: str,
    version_id: str,
    tenant_id: str,
    storage_path: str,
    file_type: str,
    sensitivity_label: str = "internal",
    role_tags: Optional[list] = None,
    tags: Optional[list] = None,
) -> dict:
    """
    Full ingestion pipeline for a single document version.

    Steps:
    1. Load raw file from storage
    2. Parse into structured sections
    3. Validate extraction quality
    4. Chunk into token-limited pieces
    5. Generate embeddings (Gemini → OpenAI fallback)
    6. Index into pgvector + Elasticsearch
    7. Update job status and document version
    """
    from app.db.models import IngestionJob, DocumentVersion, Document
    from app.ingestion.parsers import parse_document
    from app.ingestion.chunker import default_chunker
    from app.ingestion.validator import validate_ingestion
    from app.ingestion.embedder import get_embedder
    from app.ingestion.indexer import get_qdrant_indexer

    db = self.get_db()

    def update_job_status(
        status: str, error: Optional[str] = None, chunks_done: int = 0
    ):
        db.execute(
            update(IngestionJob)
            .where(IngestionJob.id == UUID(job_id))
            .values(
                status=status,
                error_message=error,
                chunks_processed=chunks_done,
                started_at=datetime.now(timezone.utc) if status == "parsing" else None,
                finished_at=datetime.now(timezone.utc)
                if status in ("done", "failed")
                else None,
            )
        )
        db.commit()

    try:
        logger.info("Ingestion job started", job_id=job_id, document_id=document_id)
        update_job_status("parsing")

        # ── Step 1: Load file ─────────────────────────────────────────────────
        file_path = Path(storage_path)
        if not file_path.exists():
            raise FileNotFoundError(f"Storage file not found: {storage_path}")

        with open(file_path, "rb") as f:
            content = f.read()

        content_hash = hashlib.sha256(content).hexdigest()
        logger.info("File loaded", size_bytes=len(content), hash=content_hash[:16])

        # ── Step 2: Parse ─────────────────────────────────────────────────────
        filename = file_path.name
        parsed = parse_document(content, filename, file_type)

        if parsed.is_empty:
            raise ValueError(f"Document parsed to empty content: {filename}")

        # ── Step 3: Validate extraction ───────────────────────────────────────
        validation = validate_ingestion(parsed, document_id=document_id)
        if not validation.is_valid:
            raise ValueError(
                f"Ingestion validation failed: {'; '.join(validation.errors)}"
            )

        if validation.warnings:
            logger.warning("Ingestion warnings", warnings=validation.warnings)

        # ── Step 4: Chunk ─────────────────────────────────────────────────────
        update_job_status("chunking")
        chunks = default_chunker.chunk(
            parsed_doc=parsed,
            document_id=document_id,
            version_id=version_id,
            tenant_id=tenant_id,
        )
        logger.info("Chunking done", chunk_count=len(chunks))

        # ── Step 5: Embed ─────────────────────────────────────────────────────
        update_job_status("embedding")
        embedder = get_embedder()
        chunks = _run_async(embedder.embed_chunks(chunks))

        embedded_count = sum(1 for c in chunks if "embedding" in c.metadata)
        if embedded_count == 0:
            raise RuntimeError("No chunks were successfully embedded")

        # ── Step 6: Delete old version from indexes ───────────────────────────
        update_job_status("indexing")
        qdrant_indexer = get_qdrant_indexer()

        # Clean up any pre-existing chunks for this version (idempotent re-run)
        _run_async(qdrant_indexer.delete_version(version_id))

        # ── Step 7: Index into Qdrant ─────────────────────────────────────────
        stored_count = _run_async(
            qdrant_indexer.upsert_chunks(
                chunks=chunks,
                sensitivity_label=sensitivity_label,
                role_tags=role_tags or ["viewer"],
                tags=tags or [],
            )
        )

        # ── Step 8: Finalize ──────────────────────────────────────────────────
        db.execute(
            update(DocumentVersion)
            .where(DocumentVersion.id == UUID(version_id))
            .values(
                status="ready",
                chunk_count=stored_count,
                embedding_model=settings.gemini_embed_model,
            )
        )
        db.execute(
            update(Document)
            .where(Document.id == UUID(document_id))
            .values(current_version_id=UUID(version_id))
        )

        update_job_status("done", chunks_done=stored_count)

        logger.info(
            "Ingestion complete",
            job_id=job_id,
            document_id=document_id,
            chunks=stored_count,
        )
        return {"status": "done", "chunks": stored_count, "job_id": job_id}

    except Exception as exc:
        error_msg = str(exc)
        logger.error(
            "Ingestion job failed", job_id=job_id, error=error_msg, exc_info=True
        )
        update_job_status("failed", error=error_msg)

        # Retry transient failures
        if self.request.retries < self.max_retries:
            raise self.retry(exc=exc, countdown=60 * (2**self.request.retries))

        return {"status": "failed", "error": error_msg, "job_id": job_id}


@celery_app.task(
    name="app.ingestion.jobs.delete_document_index",
    queue="ingestion",
)
def delete_document_index(document_id: str, version_id: str) -> dict:
    """Remove all index entries for a document (called on document deletion)."""
    from app.ingestion.indexer import get_qdrant_indexer

    _run_async(get_qdrant_indexer().delete_version(version_id))
    logger.info(
        "Document index deleted", document_id=document_id, version_id=version_id
    )
    return {"status": "deleted"}
