"""
Document upload and management API.
"""

import hashlib
import os
from pathlib import Path
from typing import List, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_active_user, get_db, require_role
from app.core.config import settings
from app.core.logging import get_logger
from app.db.models import ACLMapping, Document, DocumentVersion, IngestionJob, User

router = APIRouter()
logger = get_logger(__name__)


class DocumentOut(BaseModel):
    id: str
    title: str
    file_type: str
    sensitivity_label: str
    status: str
    chunk_count: int
    created_at: str
    tags: List[str]


class DocumentListResponse(BaseModel):
    documents: List[DocumentOut]
    total: int


@router.post("/documents/upload", status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    file: UploadFile = File(...),
    sensitivity_label: str = Form("internal"),
    tags: str = Form(""),  # comma-separated
    allowed_roles: str = Form("viewer"),  # comma-separated role names
    current_user: User = Depends(require_role("editor", "admin")),
    db: AsyncSession = Depends(get_db),
):
    """
    Upload a document for ingestion.

    - File is stored in object storage
    - Ingestion job is queued (async)
    - Returns job_id for status polling

    Allowed file types: pdf, docx, md, txt, html, yaml, yml
    Max size: 50MB
    """
    # ── Validate file type ─────────────────────────────────────────────────────
    file_ext = Path(file.filename).suffix.lower().lstrip(".")
    if file_ext not in settings.allowed_file_types:
        raise HTTPException(
            status_code=400,
            detail=f"File type '{file_ext}' not allowed. Supported: {settings.allowed_file_types}",
        )

    # ── Validate sensitivity label ─────────────────────────────────────────────
    valid_labels = {"public", "internal", "confidential", "restricted"}
    if sensitivity_label not in valid_labels:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid sensitivity_label. Must be one of {valid_labels}",
        )

    # ── Read and validate file size ────────────────────────────────────────────
    content = await file.read()
    if len(content) > settings.max_file_size_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Max size: {settings.max_file_size_mb}MB",
        )

    # ── Compute content hash (for dedup) ─────────────────────────────────────
    content_hash = hashlib.sha256(content).hexdigest()

    # ── Check for duplicate content hash in this tenant ───────────────────────
    existing = await db.execute(
        select(DocumentVersion)
        .join(Document)
        .where(
            DocumentVersion.content_hash == content_hash,
            Document.tenant_id == current_user.tenant_id,
        )
    )
    existing_version = existing.scalars().first()
    if existing_version:
        logger.info("Duplicate document detected", hash=content_hash[:16])
        return {
            "status": "duplicate",
            "message": "Document with identical content already exists",
            "existing_document_id": str(existing_version.document_id),
        }

    # ── Store file ─────────────────────────────────────────────────────────────
    storage_path = await _store_file(
        content, file.filename, str(current_user.tenant_id)
    )

    # ── Create DB records ──────────────────────────────────────────────────────
    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    role_list = [r.strip() for r in allowed_roles.split(",") if r.strip()]

    doc = Document(
        id=uuid4(),
        tenant_id=current_user.tenant_id,
        title=Path(file.filename).stem,
        source_path=str(storage_path),
        file_type=file_ext,
        sensitivity_label=sensitivity_label,
        created_by=current_user.id,
        tags=tag_list,
    )
    db.add(doc)
    await db.flush()

    version = DocumentVersion(
        id=uuid4(),
        document_id=doc.id,
        version_number=1,
        content_hash=content_hash,
        file_size_bytes=len(content),
        storage_path=str(storage_path),
        status="pending",
        embedding_model=settings.gemini_embed_model,
    )
    db.add(version)
    await db.flush()

    # Update document to point to current version
    doc.current_version_id = version.id

    # Create ACL mappings
    for role_name in role_list:
        acl = ACLMapping(
            document_id=doc.id,
            tenant_id=current_user.tenant_id,
            role_name=role_name,
            permission="read",
        )
        db.add(acl)

    # Create ingestion job record
    job = IngestionJob(
        id=uuid4(),
        document_id=doc.id,
        version_id=version.id,
        tenant_id=current_user.tenant_id,
        status="queued",
    )
    db.add(job)
    await db.commit()

    # ── Queue Celery task ──────────────────────────────────────────────────────
    from app.ingestion.jobs import ingest_document

    task = ingest_document.delay(
        job_id=str(job.id),
        document_id=str(doc.id),
        version_id=str(version.id),
        tenant_id=str(current_user.tenant_id),
        storage_path=str(storage_path),
        file_type=file_ext,
        sensitivity_label=sensitivity_label,
        role_tags=role_list,
        tags=tag_list,
    )

    # Store Celery task ID
    job.celery_task_id = task.id
    await db.commit()

    logger.info(
        "Document upload queued",
        document_id=str(doc.id),
        job_id=str(job.id),
        file_type=file_ext,
        size_bytes=len(content),
    )

    return {
        "status": "queued",
        "document_id": str(doc.id),
        "version_id": str(version.id),
        "job_id": str(job.id),
        "message": "Document queued for ingestion. Use /documents/job/{job_id} to check status.",
    }


@router.get("/documents/job/{job_id}")
async def get_ingestion_status(
    job_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Check the status of a document ingestion job."""
    job = await db.get(IngestionJob, UUID(job_id))
    if not job or str(job.tenant_id) != str(current_user.tenant_id):
        raise HTTPException(status_code=404, detail="Job not found")

    return {
        "job_id": str(job.id),
        "document_id": str(job.document_id),
        "status": job.status,
        "chunks_processed": job.chunks_processed,
        "error_message": job.error_message,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


@router.get("/documents", response_model=DocumentListResponse)
async def list_documents(
    skip: int = 0,
    limit: int = 20,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List documents accessible to the current user."""
    user_roles = current_user.role_names or ["viewer"]

    # Documents the user can access (via ACL)
    result = await db.execute(
        select(Document, DocumentVersion)
        .join(
            DocumentVersion,
            Document.current_version_id == DocumentVersion.id,
            isouter=True,
        )
        .join(ACLMapping, ACLMapping.document_id == Document.id)
        .where(
            Document.tenant_id == current_user.tenant_id,
            Document.is_active == True,
            ACLMapping.role_name.in_(user_roles),
        )
        .offset(skip)
        .limit(limit)
        .distinct()
    )
    rows = result.fetchall()

    docs_out = []
    for doc, version in rows:
        docs_out.append(
            DocumentOut(
                id=str(doc.id),
                title=doc.title,
                file_type=doc.file_type,
                sensitivity_label=doc.sensitivity_label,
                status=version.status if version else "unknown",
                chunk_count=version.chunk_count if version else 0,
                created_at=doc.created_at.isoformat(),
                tags=doc.tags or [],
            )
        )

    return DocumentListResponse(documents=docs_out, total=len(docs_out))


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: str,
    current_user: User = Depends(require_role("editor", "admin")),
    db: AsyncSession = Depends(get_db),
):
    """Soft-delete a document and queue index cleanup."""
    doc = await db.get(Document, UUID(document_id))
    if not doc or str(doc.tenant_id) != str(current_user.tenant_id):
        raise HTTPException(status_code=404, detail="Document not found")

    doc.is_active = False
    await db.commit()

    # Queue ES index cleanup
    if doc.current_version_id:
        from app.ingestion.jobs import delete_document_index

        delete_document_index.delay(
            document_id=document_id,
            version_id=str(doc.current_version_id),
        )

    return None


async def _store_file(content: bytes, filename: str, tenant_id: str) -> Path:
    """Store raw file content to object storage."""
    import aiofiles

    storage_path = Path(settings.storage_local_path) / tenant_id / filename
    storage_path.parent.mkdir(parents=True, exist_ok=True)

    async with aiofiles.open(storage_path, "wb") as f:
        await f.write(content)

    return storage_path
