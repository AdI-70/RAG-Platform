"""
Retrieval debug endpoint — internal use only (admin/sre roles).
Shows full pipeline trace for a query for tuning retrieval quality.
"""

from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_role
from app.db.models import User
from app.retrieval.pipeline import RetrievalRequest, get_retrieval_pipeline

router = APIRouter()


class DebugQueryRequest(BaseModel):
    query: str
    top_k: int = 10
    user_roles: List[str] = ["admin"]


class DebugChunkOut(BaseModel):
    chunk_id: str
    document_id: str
    text_preview: str
    section_title: Optional[str]
    page_number: Optional[int]
    score: float
    source: str
    sensitivity_label: str
    role_tags: List[str]


class DebugQueryResponse(BaseModel):
    query: str
    injection_blocked: bool
    injection_reason: str
    chunks: List[DebugChunkOut]
    timing_ms: dict
    bm25_count: int
    vector_count: int
    merged_count: int
    after_acl: int
    reranked_count: int
    bm25_top_scores: List[float]
    vector_top_scores: List[float]
    rerank_scores: List[float]


@router.post("/debug/retrieval", response_model=DebugQueryResponse)
async def debug_retrieval(
    body: DebugQueryRequest,
    current_user: User = Depends(require_role("admin", "sre")),
    db: AsyncSession = Depends(get_db),
):
    """
    Debug endpoint: shows full retrieval pipeline trace.
    Only accessible to admin and sre roles.
    """
    retrieval_req = RetrievalRequest(
        query=body.query,
        tenant_id=str(current_user.tenant_id),
        user_id=str(current_user.id),
        user_roles=body.user_roles or current_user.role_names or ["admin"],
        top_k=body.top_k,
        debug=True,  # Always enable debug for this endpoint
    )

    pipeline = get_retrieval_pipeline()
    result = await pipeline.retrieve(retrieval_req, db)
    d = result.debug

    return DebugQueryResponse(
        query=body.query,
        injection_blocked=result.injection_blocked,
        injection_reason=result.injection_reason,
        chunks=[
            DebugChunkOut(
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                text_preview=c.text[:300],
                section_title=c.section_title,
                page_number=c.page_number,
                score=c.score,
                source=c.source,
                sensitivity_label=c.sensitivity_label,
                role_tags=c.role_tags or [],
            )
            for c in result.chunks
        ],
        timing_ms=d.timing_ms if d else {},
        bm25_count=d.bm25_count if d else 0,
        vector_count=d.vector_count if d else 0,
        merged_count=d.merged_count if d else 0,
        after_acl=d.after_acl if d else 0,
        reranked_count=d.reranked_count if d else 0,
        bm25_top_scores=d.bm25_top_scores if d else [],
        vector_top_scores=d.vector_top_scores if d else [],
        rerank_scores=d.rerank_scores if d else [],
    )
