"""
Near-duplicate detection for the ingestion pipeline.

Before indexing, chunks are screened against already-indexed content in Qdrant
using cosine similarity.  Chunks that are too similar to existing content
(score >= DUPLICATE_SIMILARITY_THRESHOLD) are flagged and skipped to avoid
polluting the vector store with duplicate signal.

This satisfies Project 6's requirement:
    "cosine similarity > 0.95 → flag/skip duplicate"

The threshold is configurable via settings.duplicate_similarity_threshold.

Usage:
    from app.ingestion.deduplicator import Deduplicator

    deduplicator = Deduplicator()
    unique, skipped = await deduplicator.filter_duplicates(chunks, tenant_id)
"""

import asyncio
from dataclasses import dataclass
from typing import List, Tuple, Optional

from app.core.config import settings
from app.core.logging import get_logger
from app.ingestion.chunker import Chunk

logger = get_logger(__name__)


@dataclass
class DeduplicationResult:
    unique_chunks: List[Chunk]
    skipped_chunks: List[Chunk]
    duplicate_pairs: List[Tuple[str, str, float]]  # (new_chunk_id, existing_chunk_id, similarity)

    @property
    def total(self) -> int:
        return len(self.unique_chunks) + len(self.skipped_chunks)

    @property
    def skip_rate(self) -> float:
        if self.total == 0:
            return 0.0
        return len(self.skipped_chunks) / self.total


class Deduplicator:
    """
    Screens new chunks for near-duplicates against content already in Qdrant.

    Uses dense vector search (cosine similarity) to find near-duplicate chunks.
    The threshold is read from settings.duplicate_similarity_threshold (default 0.95).

    Exact duplicates (same content_hash) are always skipped, regardless of threshold,
    with no Qdrant query needed.
    """

    def __init__(
        self,
        threshold: Optional[float] = None,
        enabled: Optional[bool] = None,
    ):
        self.threshold = threshold if threshold is not None else settings.duplicate_similarity_threshold
        self.enabled = enabled if enabled is not None else settings.deduplication_enabled

    async def filter_duplicates(
        self,
        chunks: List[Chunk],
        tenant_id: str,
        embeddings: Optional[List[List[float]]] = None,
    ) -> DeduplicationResult:
        """
        Filter near-duplicate chunks before indexing.

        Args:
            chunks: Candidate chunks from the chunker.
            tenant_id: Tenant scope for Qdrant ACL filtering.
            embeddings: Pre-computed dense embeddings (one per chunk). If not
                        provided, deduplication falls back to hash-only checking.

        Returns:
            DeduplicationResult with unique/skipped chunks and pair details.
        """
        if not self.enabled:
            logger.debug("Deduplication disabled — passing all chunks through")
            return DeduplicationResult(
                unique_chunks=list(chunks),
                skipped_chunks=[],
                duplicate_pairs=[],
            )

        unique: List[Chunk] = []
        skipped: List[Chunk] = []
        pairs: List[Tuple[str, str, float]] = []

        # ── Pass 1: exact content-hash deduplication (no Qdrant needed) ──────
        seen_hashes: set = set()
        hash_unique: List[Chunk] = []
        for chunk in chunks:
            if chunk.content_hash in seen_hashes:
                skipped.append(chunk)
                logger.debug(
                    "Exact duplicate skipped (content hash)",
                    chunk_id=chunk.chunk_id,
                    content_hash=chunk.content_hash[:12],
                )
            else:
                seen_hashes.add(chunk.content_hash)
                hash_unique.append(chunk)

        # ── Pass 2: vector-based near-duplicate detection against Qdrant ──────
        if embeddings and hash_unique:
            near_dupes = await self._check_vector_duplicates(
                chunks=hash_unique,
                embeddings=embeddings,
                tenant_id=tenant_id,
            )
            for chunk, is_dupe, similar_id, score in near_dupes:
                if is_dupe:
                    skipped.append(chunk)
                    pairs.append((chunk.chunk_id, similar_id, score))
                    logger.info(
                        "Near-duplicate skipped",
                        chunk_id=chunk.chunk_id,
                        similar_to=similar_id,
                        similarity=f"{score:.3f}",
                        threshold=self.threshold,
                    )
                else:
                    unique.append(chunk)
        else:
            # No embeddings provided — accept all hash-unique chunks
            unique.extend(hash_unique)

        logger.info(
            "Deduplication complete",
            total=len(chunks),
            unique=len(unique),
            skipped=len(skipped),
            threshold=self.threshold,
        )

        return DeduplicationResult(
            unique_chunks=unique,
            skipped_chunks=skipped,
            duplicate_pairs=pairs,
        )

    async def _check_vector_duplicates(
        self,
        chunks: List[Chunk],
        embeddings: List[List[float]],
        tenant_id: str,
    ) -> List[Tuple[Chunk, bool, str, float]]:
        """
        For each chunk, query Qdrant for the nearest existing vector.
        Returns (chunk, is_duplicate, nearest_id, similarity) tuples.
        """
        from qdrant_client import AsyncQdrantClient
        from qdrant_client.models import Filter, FieldCondition, MatchValue

        client = AsyncQdrantClient(url=settings.qdrant_url)
        collection = settings.qdrant_collection

        tenant_filter = Filter(
            must=[FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id))]
        )

        results = []

        async def _check_one(chunk: Chunk, embedding: List[float]):
            try:
                hits = await client.search(
                    collection_name=collection,
                    query_vector=("dense", embedding),
                    query_filter=tenant_filter,
                    limit=1,
                    with_payload=False,
                    score_threshold=self.threshold,
                )
                if hits:
                    return (chunk, True, str(hits[0].id), hits[0].score)
                return (chunk, False, "", 0.0)
            except Exception as e:
                # If Qdrant is unavailable, fail open (accept the chunk)
                logger.warning(
                    "Deduplication Qdrant query failed — accepting chunk",
                    chunk_id=chunk.chunk_id,
                    error=str(e),
                )
                return (chunk, False, "", 0.0)

        tasks = [_check_one(chunk, emb) for chunk, emb in zip(chunks, embeddings)]
        results = list(await asyncio.gather(*tasks))
        return results


# Module-level singleton
_deduplicator: Optional[Deduplicator] = None


def get_deduplicator() -> Deduplicator:
    global _deduplicator
    if _deduplicator is None:
        _deduplicator = Deduplicator()
    return _deduplicator
