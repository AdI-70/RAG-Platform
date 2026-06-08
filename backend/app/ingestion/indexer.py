"""
Indexer: stores chunks in Qdrant (Hybrid Search).
Handles idempotent upserts and cleanup of old version chunks.
"""

import asyncio
from typing import List
from uuid import UUID

from qdrant_client import AsyncQdrantClient
from qdrant_client.models import (
    PointStruct,
    VectorParams,
    Distance,
    SparseVectorParams,
    SparseVector,
    SparseIndexParams,
)

from app.core.config import settings
from app.core.logging import get_logger
from app.ingestion.chunker import Chunk

logger = get_logger(__name__)


class QdrantIndexer:
    """Stores chunk embeddings and metadata in Qdrant."""

    def __init__(self):
        self._client = None
        self._sparse_model = None

    async def _get_client(self) -> AsyncQdrantClient:
        if self._client is None:
            qdrant_url = getattr(settings, "qdrant_url", "http://qdrant:6333")
            self._client = AsyncQdrantClient(url=qdrant_url)
        return self._client

    def _get_sparse_model(self):
        if self._sparse_model is None:
            from fastembed import SparseTextEmbedding

            self._sparse_model = SparseTextEmbedding(
                model_name="prithivida/Splade_PP_en_v1"
            )
        return self._sparse_model

    async def ensure_collection(self) -> None:
        """Create the Qdrant collection if it doesn't exist."""
        client = await self._get_client()
        collection_name = getattr(settings, "qdrant_collection", "documents")

        if await client.collection_exists(collection_name=collection_name):
            return

        await client.create_collection(
            collection_name=collection_name,
            vectors_config={
                "dense": VectorParams(
                    size=768,  # Gemini embeddings size
                    distance=Distance.COSINE,
                )
            },
            sparse_vectors_config={
                "sparse": SparseVectorParams(
                    index=SparseIndexParams(
                        on_disk=False,
                    )
                )
            },
        )

        # Create payload indexes for ACL filtering
        await client.create_payload_index(
            collection_name=collection_name,
            field_name="tenant_id",
            field_schema="keyword",
        )
        await client.create_payload_index(
            collection_name=collection_name,
            field_name="role_tags",
            field_schema="keyword",
        )
        await client.create_payload_index(
            collection_name=collection_name,
            field_name="sensitivity_label",
            field_schema="keyword",
        )
        await client.create_payload_index(
            collection_name=collection_name,
            field_name="version_id",
            field_schema="keyword",
        )

        logger.info("Qdrant collection and indexes created", collection=collection_name)

    async def upsert_chunks(
        self,
        chunks: List[Chunk],
        sensitivity_label: str = "internal",
        role_tags: List[str] = None,
        tags: List[str] = None,
    ) -> int:
        """
        Upsert chunks into Qdrant collection with dense and sparse vectors.
        """
        if not chunks:
            return 0

        client = await self._get_client()
        collection_name = getattr(settings, "qdrant_collection", "documents")

        # Generate sparse embeddings synchronously (fastembed is CPU bound)
        sparse_model = self._get_sparse_model()
        texts = [c.text for c in chunks]

        loop = asyncio.get_event_loop()
        sparse_embeddings = await loop.run_in_executor(
            None, lambda: list(sparse_model.embed(texts))
        )

        points = []
        for i, chunk in enumerate(chunks):
            embedding = chunk.metadata.pop("embedding", None)
            if embedding is None:
                logger.warning(
                    "Chunk has no dense embedding, skipping", chunk_id=chunk.chunk_id
                )
                continue

            sparse_embedding = sparse_embeddings[i]

            payload = {
                "chunk_id": chunk.chunk_id,
                "document_id": chunk.document_id,
                "version_id": chunk.version_id,
                "tenant_id": chunk.tenant_id,
                "chunk_index": chunk.chunk_index,
                "text": chunk.text,
                "section_title": chunk.section_title or "",
                "page_number": chunk.page_number,
                "token_count": chunk.token_count,
                "content_hash": chunk.content_hash,
                "sensitivity_label": sensitivity_label,
                "role_tags": role_tags or ["viewer"],
                "tags": tags or [],
                "metadata": chunk.metadata,
            }

            points.append(
                PointStruct(
                    id=chunk.chunk_id,  # UUID string works directly in Qdrant
                    vector={
                        "dense": embedding,
                        "sparse": SparseVector(
                            indices=sparse_embedding.indices.tolist(),
                            values=sparse_embedding.values.tolist(),
                        ),
                    },
                    payload=payload,
                )
            )

        if points:
            await client.upsert(
                collection_name=collection_name,
                points=points,
            )
            logger.info("Qdrant chunks stored", count=len(points))

        return len(points)

    async def delete_version(self, version_id: str) -> None:
        """Delete all chunks for a given document version."""
        client = await self._get_client()
        collection_name = getattr(settings, "qdrant_collection", "documents")

        from qdrant_client.models import Filter, FieldCondition, MatchValue

        await client.delete(
            collection_name=collection_name,
            points_selector=Filter(
                must=[
                    FieldCondition(key="version_id", match=MatchValue(value=version_id))
                ]
            ),
        )
        logger.info("Qdrant chunks deleted for version", version_id=version_id)

    async def ping(self) -> bool:
        """Check Qdrant connectivity."""
        try:
            client = await self._get_client()
            return await client.client.ping()
        except Exception:
            return False


# Module-level singleton
_qdrant_indexer: QdrantIndexer = None


def get_qdrant_indexer() -> QdrantIndexer:
    global _qdrant_indexer
    if _qdrant_indexer is None:
        _qdrant_indexer = QdrantIndexer()
    return _qdrant_indexer


# Expose as QdrantClientCheck for main.py health check
class QdrantClientCheck:
    @staticmethod
    async def ensure_index():
        await get_qdrant_indexer().ensure_collection()

    @staticmethod
    async def ping() -> bool:
        return await get_qdrant_indexer().ping()
