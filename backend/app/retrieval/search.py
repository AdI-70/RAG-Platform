"""
Hybrid search using Qdrant (Dense + Sparse).
Returns semantically similar chunks based on query embedding and sparse BM25-like vectors.
"""
from typing import List, Optional, Dict, Any
from dataclasses import dataclass, field
from qdrant_client.models import Filter, FieldCondition, MatchValue, MatchAny
from qdrant_client import AsyncQdrantClient

from app.core.config import settings
from app.core.logging import get_logger
from app.ingestion.indexer import get_qdrant_indexer

@dataclass
class RetrievalCandidate:
    chunk_id: str
    document_id: str
    version_id: str
    tenant_id: str
    text: str
    section_title: str
    page_number: Optional[int]
    score: float
    source: str            # 'bm25' | 'vector' | 'hybrid'
    sensitivity_label: str = "internal"
    metadata: Dict[str, Any] = field(default_factory=dict)
    role_tags: List[str] = field(default_factory=list)

logger = get_logger(__name__)


class QdrantSearcher:
    """
    Hybrid search using Qdrant.
    Applies tenant isolation and ACL filtering via payload filters.
    """

    async def search(
        self,
        query_text: str,
        query_embedding: List[float],
        tenant_id: str,
        top_k: int = None,
        allowed_roles: Optional[List[str]] = None,
        sensitivity_labels: Optional[List[str]] = None,
    ) -> List[RetrievalCandidate]:
        """
        Perform hybrid search with server-side ACL filtering.
        """
        if top_k is None:
            top_k = settings.vector_top_k

        indexer = get_qdrant_indexer()
        client: AsyncQdrantClient = await indexer._get_client()
        collection_name = getattr(settings, "qdrant_collection", "documents")

        # Build ACL and tenant filters
        must_conditions = [
            FieldCondition(
                key="tenant_id",
                match=MatchValue(value=tenant_id)
            )
        ]

        if allowed_roles:
            must_conditions.append(
                FieldCondition(
                    key="role_tags",
                    match=MatchAny(any=allowed_roles)
                )
            )

        if sensitivity_labels:
            must_conditions.append(
                FieldCondition(
                    key="sensitivity_label",
                    match=MatchAny(any=sensitivity_labels)
                )
            )

        query_filter = Filter(must=must_conditions)

        # Generate sparse embedding for query
        sparse_model = indexer._get_sparse_model()
        # FastEmbed sparse model
        import asyncio
        loop = asyncio.get_event_loop()
        sparse_result = await loop.run_in_executor(None, lambda: list(sparse_model.embed([query_text]))[0])
        
        from qdrant_client.models import NamedSparseVector, NamedVector
        
        try:
            # Qdrant Hybrid Search (since 1.7.0, we use search_batch with prefetch for RRF, 
            # or in 1.10+ we can use query() with fusion. We will do manual prefetch approach for older compatibility 
            # or use the recommended prefetch parameter in standard search if available).
            # For simplicity using standard dual queries and manual RRF if query() isn't available,
            # but Qdrant `query_points` natively supports fusion. Let's use `query_points` if possible, 
            # or fallback to dual search. Since Qdrant client 1.9+ supports `query_points` with `prefetch`.
            from qdrant_client.models import Prefetch, FusionQuery
            
            response = await client.query_points(
                collection_name=collection_name,
                prefetch=[
                    Prefetch(
                        query=query_embedding,
                        using="dense",
                        limit=top_k * 2,
                        filter=query_filter,
                    ),
                    Prefetch(
                        query=NamedSparseVector(
                            name="sparse",
                            indices=sparse_result.indices.tolist(),
                            values=sparse_result.values.tolist(),
                        ),
                        limit=top_k * 2,
                        filter=query_filter,
                    ),
                ],
                query=FusionQuery(fusion="rrf"),
                limit=top_k,
            )
            points = response.points
        except Exception as e:
            logger.error("Qdrant search failed", error=str(e))
            return []

        candidates = []
        for point in points:
            payload = point.payload or {}
            candidates.append(RetrievalCandidate(
                chunk_id=str(point.id),
                document_id=payload.get("document_id", ""),
                version_id=payload.get("version_id", ""),
                tenant_id=payload.get("tenant_id", ""),
                text=payload.get("text", ""),
                section_title=payload.get("section_title", ""),
                page_number=payload.get("page_number"),
                score=float(point.score),
                source="hybrid",
                sensitivity_label=payload.get("sensitivity_label", "internal"),
                metadata=payload.get("metadata", {}),
                role_tags=payload.get("role_tags", []),
            ))

        logger.info("Qdrant search complete", results=len(candidates))
        return candidates


# Module-level singleton
_qdrant_searcher: Optional[QdrantSearcher] = None

def get_qdrant_searcher() -> QdrantSearcher:
    global _qdrant_searcher
    if _qdrant_searcher is None:
        _qdrant_searcher = QdrantSearcher()
    return _qdrant_searcher
