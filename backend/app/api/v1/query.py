"""
Main query endpoint — the heart of the RAG platform.
"""

import time
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_active_user, get_db, get_tenant_id
from app.core.config import settings
from app.db.models import User
from app.generation.pipeline import GenerationRequest, get_generation_pipeline
from app.retrieval.pipeline import RetrievalRequest, get_retrieval_pipeline

router = APIRouter()


class QueryRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000, description="User question")
    top_k: Optional[int] = Field(5, ge=1, le=20)
    use_pro_model: bool = False
    debug: bool = False
    conversation_history: Optional[List[dict]] = None
    model_provider: str = "auto"


class CitationOut(BaseModel):
    doc_id: str
    chunk_id: Optional[str]
    text_snippet: str
    section_title: Optional[str]
    page_number: Optional[int]
    verified: bool


class QueryResponse(BaseModel):
    answer_id: str
    answer: str
    citations: List[CitationOut]
    is_grounded: bool
    is_insufficient: bool
    model_used: str
    latency_ms: int
    cost_usd: float
    safety_warnings: List[str] = []
    debug_info: Optional[dict] = None


@router.post("/query", response_model=QueryResponse)
async def query(
    body: QueryRequest,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Execute a RAG query against the document corpus.

    Security:
    - Authentication required
    - ACL filtering applied server-side in retrieval
    - Injection scan before retrieval
    - Output safety check before returning
    - Audit log written on every call
    """
    tenant_id = str(current_user.tenant_id)
    user_roles = current_user.role_names or ["viewer"]

    from app.core.cache import (
        generate_cache_key,
        get_cached_response,
        set_cached_response,
    )

    # 1. Check Redis Cache
    cache_key = generate_cache_key(tenant_id, user_roles, body.query, body.top_k)
    cached_data = await get_cached_response(cache_key)
    if cached_data and not body.debug:
        # Reconstruct response from cache
        return QueryResponse(**cached_data)

    # Build retrieval request
    retrieval_req = RetrievalRequest(
        query=body.query,
        tenant_id=tenant_id,
        user_id=str(current_user.id),
        user_roles=user_roles,
        top_k=body.top_k,
        debug=body.debug,
    )

    # Run retrieval pipeline
    retrieval_pipeline = get_retrieval_pipeline()
    retrieval_result = await retrieval_pipeline.retrieve(retrieval_req, db)

    # Handle injection block
    if retrieval_result.injection_blocked:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "query_blocked",
                "reason": "Query was blocked by security filters.",
                "code": "INJECTION_DETECTED",
            },
        )

    # Run generation pipeline
    gen_req = GenerationRequest(
        query=body.query,
        retrieval_result=retrieval_result,
        user_id=str(current_user.id),
        tenant_id=tenant_id,
        conversation_history=body.conversation_history,
        use_pro_model=body.use_pro_model,
        debug=body.debug,
        model_provider=body.model_provider,
    )

    gen_pipeline = get_generation_pipeline()
    gen_response = await gen_pipeline.generate(gen_req, db)

    # Build debug info if requested
    debug_info = None
    if body.debug and retrieval_result.debug:
        d = retrieval_result.debug
        debug_info = {
            "bm25_results": d.bm25_count,
            "vector_results": d.vector_count,
            "merged": d.merged_count,
            "after_acl": d.after_acl,
            "reranked": d.reranked_count,
            "rerank_scores": d.rerank_scores,
            "timing_ms": d.timing_ms,
        }

    response_obj = QueryResponse(
        answer_id=gen_response.answer_id,
        answer=gen_response.answer_text,
        citations=[
            CitationOut(
                doc_id=c.doc_id,
                chunk_id=c.chunk_id,
                text_snippet=c.text_snippet,
                section_title=c.section_title,
                page_number=c.page_number,
                verified=c.verified,
            )
            for c in gen_response.citations
        ],
        is_grounded=gen_response.is_grounded,
        is_insufficient=gen_response.is_insufficient,
        model_used=gen_response.model_used,
        latency_ms=gen_response.latency_ms,
        cost_usd=gen_response.cost_usd,
        safety_warnings=gen_response.safety_warnings,
        debug_info=debug_info,
    )

    # 2. Save to Cache if grounded and successful
    if response_obj.is_grounded and not response_obj.safety_warnings and not body.debug:
        await set_cached_response(
            cache_key, response_obj.model_dump(), ttl=settings.redis_cache_ttl
        )

    return response_obj


@router.post("/query/feedback/{answer_id}")
async def submit_feedback(
    answer_id: str,
    rating: int,
    comment: Optional[str] = None,
    is_hallucination: Optional[bool] = None,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Submit user feedback on an answer (1–5 stars)."""
    from app.db.models import FeedbackRecord, Answer
    from sqlalchemy import select

    if not (1 <= rating <= 5):
        raise HTTPException(status_code=400, detail="Rating must be 1–5")

    answer = await db.get(Answer, UUID(answer_id))
    if not answer or str(answer.tenant_id) != str(current_user.tenant_id):
        raise HTTPException(status_code=404, detail="Answer not found")

    feedback = FeedbackRecord(
        answer_id=UUID(answer_id),
        user_id=current_user.id,
        rating=rating,
        comment=comment,
        is_hallucination=is_hallucination,
    )
    db.add(feedback)
    await db.commit()
    return {"status": "recorded", "answer_id": answer_id}
