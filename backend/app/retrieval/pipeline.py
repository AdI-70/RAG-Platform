"""
Full retrieval pipeline orchestrating:
1. Injection scan
2. Qdrant Hybrid Search (Dense + Sparse)
3. Server-side ACL verification
4. Cross-encoder reranking
5. Debug information assembly

This is the single entry point for all queries.
"""

import asyncio
import time
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.core.security import scan_for_injection
from app.ingestion.embedder import get_embedder
from app.retrieval.search import get_qdrant_searcher, RetrievalCandidate
from app.retrieval.hybrid import deduplicate_by_content
from app.retrieval.reranker import get_cross_encoder_reranker

logger = get_logger(__name__)

# Sensitivity label access map: role -> max label they can see
ROLE_SENSITIVITY_ACCESS = {
    "viewer": ["public", "internal"],
    "editor": ["public", "internal"],
    "sre": ["public", "internal", "confidential"],
    "security": ["public", "internal", "confidential", "restricted"],
    "admin": ["public", "internal", "confidential", "restricted"],
}


@dataclass
class RetrievalRequest:
    query: str
    tenant_id: str
    user_id: str
    user_roles: List[str]
    top_k: int = None
    debug: bool = False


@dataclass
class RetrievalDebugInfo:
    bm25_count: int = 0
    vector_count: int = 0
    merged_count: int = 0
    after_dedup: int = 0
    after_acl: int = 0
    reranked_count: int = 0
    bm25_top_scores: List[float] = field(default_factory=list)
    vector_top_scores: List[float] = field(default_factory=list)
    rerank_scores: List[float] = field(default_factory=list)
    timing_ms: Dict[str, int] = field(default_factory=dict)
    injection_scan: str = "passed"


@dataclass
class RetrievalResult:
    chunks: List[RetrievalCandidate]
    query: str
    debug: Optional[RetrievalDebugInfo] = None
    injection_blocked: bool = False
    injection_reason: str = ""


class RetrievalPipeline:
    """
    Orchestrates the full hybrid retrieval pipeline using Qdrant.
    """

    async def retrieve(
        self,
        request: RetrievalRequest,
        db: AsyncSession,
    ) -> RetrievalResult:
        """
        Execute full retrieval pipeline for a user query.
        """
        debug = RetrievalDebugInfo() if request.debug else None
        t0 = time.perf_counter()

        # ── Step 1: Injection scan ────────────────────────────────────────────
        is_injection, reason = scan_for_injection(request.query)
        if is_injection:
            logger.warning(
                "Query blocked: prompt injection detected",
                user_id=request.user_id,
                reason=reason,
                query_prefix=request.query[:50],
            )
            if debug:
                debug.injection_scan = f"BLOCKED: {reason}"
            return RetrievalResult(
                chunks=[],
                query=request.query,
                debug=debug,
                injection_blocked=True,
                injection_reason=reason,
            )

        # ── Step 2: Determine accessible sensitivity labels ───────────────────
        allowed_sensitivity = set()
        for role in request.user_roles:
            allowed_sensitivity.update(ROLE_SENSITIVITY_ACCESS.get(role, ["public"]))
        sensitivity_labels = list(allowed_sensitivity)

        # ── Step 3: Generate query embedding ─────────────────────────────────
        t_embed = time.perf_counter()
        embedder = get_embedder()
        try:
            query_embedding = await embedder.embed_query(request.query)
        except Exception as e:
            logger.error("Query embedding failed", error=str(e))
            query_embedding = None

        if debug:
            debug.timing_ms["embed_ms"] = int((time.perf_counter() - t_embed) * 1000)

        # ── Step 4: Hybrid Search with Qdrant ─────────────────────────────────
        t_retrieve = time.perf_counter()
        searcher = get_qdrant_searcher()

        merged = []
        if query_embedding:
            merged = await searcher.search(
                query_text=request.query,
                query_embedding=query_embedding,
                tenant_id=request.tenant_id,
                top_k=settings.bm25_top_k,  # Initial pool size
                allowed_roles=request.user_roles,
                sensitivity_labels=sensitivity_labels,
            )

        if debug:
            debug.merged_count = len(merged)
            debug.timing_ms["retrieve_ms"] = int(
                (time.perf_counter() - t_retrieve) * 1000
            )

        # ── Step 5: Dedup ────────────────────────────────────────
        merged = deduplicate_by_content(merged)

        if debug:
            debug.after_dedup = len(merged)

        if not merged:
            logger.info("No candidates after retrieval", query=request.query[:50])
            return RetrievalResult(chunks=[], query=request.query, debug=debug)

        # ── Step 6: Secondary ACL verification ───────────────────────────────
        user_role_set = set(request.user_roles)
        verified = []
        for candidate in merged:
            if not candidate.role_tags or user_role_set.intersection(
                candidate.role_tags
            ):
                verified.append(candidate)
            else:
                logger.warning(
                    "Chunk filtered by secondary ACL check",
                    chunk_id=candidate.chunk_id,
                    chunk_roles=candidate.role_tags,
                    user_roles=request.user_roles,
                )

        if debug:
            debug.after_acl = len(verified)

        # ── Step 7: Cross-encoder reranking ───────────────────────────────────
        t_rerank = time.perf_counter()
        reranker = get_cross_encoder_reranker()
        top_k = request.top_k or settings.rerank_top_k

        reranked = await reranker.rerank(
            query=request.query,
            candidates=verified,
            top_k=top_k,
        )

        if debug:
            debug.reranked_count = len(reranked)
            debug.rerank_scores = [c.score for c in reranked]
            debug.timing_ms["rerank_ms"] = int((time.perf_counter() - t_rerank) * 1000)
            debug.timing_ms["total_ms"] = int((time.perf_counter() - t0) * 1000)

        logger.info(
            "Retrieval pipeline complete",
            query_len=len(request.query),
            final_chunks=len(reranked),
            top_score=reranked[0].score if reranked else 0.0,
            total_ms=int((time.perf_counter() - t0) * 1000),
        )
        return RetrievalResult(chunks=reranked, query=request.query, debug=debug)


# Module-level singleton
_pipeline: Optional[RetrievalPipeline] = None


def get_retrieval_pipeline() -> RetrievalPipeline:
    global _pipeline
    if _pipeline is None:
        _pipeline = RetrievalPipeline()
    return _pipeline
