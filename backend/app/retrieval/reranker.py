"""
Cross-encoder reranker using sentence-transformers.
Model: cross-encoder/ms-marco-MiniLM-L-6-v2 (~90MB, runs on CPU, no API needed).

This is the second-stage ranker that scores (query, chunk) pairs more precisely
than the first-stage BM25/vector retrievers.
"""

import asyncio
from functools import lru_cache
from typing import List, Optional

from app.core.config import settings
from app.core.logging import get_logger
from app.retrieval.search import RetrievalCandidate

logger = get_logger(__name__)


@lru_cache(maxsize=1)
def get_reranker():
    """
    Load the cross-encoder model once and cache it.
    Called at startup to warm up the model (~2-3 seconds first load).
    """
    try:
        from sentence_transformers import CrossEncoder

        logger.info("Loading reranker model", model=settings.reranker_model)
        model = CrossEncoder(settings.reranker_model, max_length=512)
        logger.info("Reranker model loaded")
        return model
    except ImportError:
        logger.error("sentence-transformers not installed. Reranking disabled.")
        return None
    except Exception as e:
        logger.error("Failed to load reranker model", error=str(e))
        return None


class CrossEncoderReranker:
    """
    Reranks retrieved candidates using a cross-encoder relevance model.

    The cross-encoder reads (query, document) pairs and outputs a relevance score.
    This is much more accurate than bi-encoder cosine similarity but slower —
    hence why it's only applied to the top-N candidates from first-stage retrieval.
    """

    def __init__(self, min_score: float = None):
        self.min_score = (
            min_score if min_score is not None else settings.reranker_min_score
        )

    async def rerank(
        self,
        query: str,
        candidates: List[RetrievalCandidate],
        top_k: int = None,
    ) -> List[RetrievalCandidate]:
        """
        Rerank candidates by (query, text) relevance using cross-encoder.

        Args:
            query: The user query
            candidates: First-stage retrieval results
            top_k: How many top results to return (default from config)

        Returns:
            Re-ranked list, highest score first, filtered by min_score threshold
        """
        if top_k is None:
            top_k = settings.rerank_top_k

        if not candidates:
            return []

        model = get_reranker()
        if model is None:
            # Reranker not available — return original order, truncated
            logger.warning("Reranker unavailable, returning first-stage results")
            return candidates[:top_k]

        # Cross-encoder pairs: list of (query, chunk_text)
        pairs = [(query, c.text[:512]) for c in candidates]

        try:
            # Run in thread pool — cross-encoder is CPU-bound (not async)
            loop = asyncio.get_event_loop()
            scores = await loop.run_in_executor(
                None,
                lambda: model.predict(
                    pairs,
                    batch_size=settings.reranker_batch_size,
                    show_progress_bar=False,
                ),
            )
        except Exception as e:
            logger.error("Reranker inference failed", error=str(e))
            return candidates[:top_k]

        # Attach rerank scores
        for candidate, score in zip(candidates, scores):
            candidate.score = float(score)
            candidate.metadata["rerank_score"] = float(score)
            candidate.metadata["rerank_model"] = settings.reranker_model

        # Sort by rerank score descending
        reranked = sorted(candidates, key=lambda c: c.score, reverse=True)

        # Apply minimum score threshold
        filtered = [c for c in reranked if c.score >= self.min_score]

        if not filtered and reranked:
            # Never return empty if we have results — take top-1 even below threshold
            filtered = [reranked[0]]
            logger.warning(
                "All chunks below min_score threshold, returning top-1",
                min_score=self.min_score,
                top_score=reranked[0].score,
            )

        result = filtered[:top_k]
        logger.info(
            "Reranking complete",
            input_count=len(candidates),
            output_count=len(result),
            top_score=result[0].score if result else 0.0,
            min_score_filtered=len(candidates) - len(filtered),
        )
        return result


# Module-level singleton
_reranker: Optional[CrossEncoderReranker] = None


def get_cross_encoder_reranker() -> CrossEncoderReranker:
    global _reranker
    if _reranker is None:
        _reranker = CrossEncoderReranker()
    return _reranker
