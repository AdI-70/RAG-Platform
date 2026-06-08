"""
Hybrid retrieval: merges BM25 and vector search results using Reciprocal Rank Fusion (RRF).
Deduplicates by chunk_id and normalizes scores.
"""

from typing import List, Optional, Dict
from collections import defaultdict

from app.core.config import settings
from app.core.logging import get_logger
from app.retrieval.search import RetrievalCandidate

logger = get_logger(__name__)

# RRF constant — standard value that balances rank influence
RRF_K = 60


def reciprocal_rank_fusion(
    bm25_results: List[RetrievalCandidate],
    vector_results: List[RetrievalCandidate],
    bm25_weight: float = None,
    vector_weight: float = None,
    top_k: int = 40,
) -> List[RetrievalCandidate]:
    """
    Merge BM25 and vector results using Reciprocal Rank Fusion (RRF).

    RRF score = Σ (weight_i / (k + rank_i))
    This is more robust than score fusion because it's insensitive to
    the magnitude differences between BM25 and cosine similarity scores.

    Args:
        bm25_results: Ranked list from BM25
        vector_results: Ranked list from vector search
        bm25_weight: Weight for BM25 contribution (default from config)
        vector_weight: Weight for vector contribution (default from config)
        top_k: Number of results to return after fusion

    Returns:
        Merged, deduplicated list ordered by RRF score
    """
    if bm25_weight is None:
        bm25_weight = settings.hybrid_bm25_weight
    if vector_weight is None:
        vector_weight = settings.hybrid_vector_weight

    # Build a lookup of chunk_id -> candidate (vector results take priority for metadata)
    candidate_map: Dict[str, RetrievalCandidate] = {}
    rrf_scores: Dict[str, float] = defaultdict(float)

    # Score from BM25 ranks
    for rank, candidate in enumerate(bm25_results, start=1):
        chunk_id = candidate.chunk_id
        rrf_scores[chunk_id] += bm25_weight * (1.0 / (RRF_K + rank))
        if chunk_id not in candidate_map:
            candidate_map[chunk_id] = candidate

    # Score from vector ranks
    for rank, candidate in enumerate(vector_results, start=1):
        chunk_id = candidate.chunk_id
        rrf_scores[chunk_id] += vector_weight * (1.0 / (RRF_K + rank))
        # Prefer vector metadata (has more detail)
        candidate_map[chunk_id] = candidate

    # Sort by RRF score and take top_k
    sorted_ids = sorted(
        rrf_scores.keys(), key=lambda cid: rrf_scores[cid], reverse=True
    )
    merged: List[RetrievalCandidate] = []

    for chunk_id in sorted_ids[:top_k]:
        candidate = candidate_map[chunk_id]
        candidate.score = rrf_scores[chunk_id]
        candidate.source = "hybrid"
        merged.append(candidate)

    logger.info(
        "RRF fusion complete",
        bm25_count=len(bm25_results),
        vector_count=len(vector_results),
        merged_count=len(merged),
        unique_after_dedup=len(candidate_map),
    )
    return merged


def deduplicate_by_content(
    candidates: List[RetrievalCandidate],
) -> List[RetrievalCandidate]:
    """
    Remove near-duplicate chunks based on content hash or text similarity.
    Keeps the highest-scored candidate when duplicates are found.
    """
    seen_hashes = set()
    unique = []
    for c in candidates:
        # Use first 64 chars of text as dedup key (handles same chunk from different index)
        text_key = c.text[:64].strip()
        if text_key not in seen_hashes:
            seen_hashes.add(text_key)
            unique.append(c)
    return unique
