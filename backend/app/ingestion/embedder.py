"""
Embedding generator using Gemini text-embedding-004 (primary) with OpenAI fallback.
Supports batching, retry logic, and model version tracking.
"""

import asyncio
import time
from typing import List, Optional

from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)

from app.core.config import settings
from app.core.logging import get_logger
from app.ingestion.chunker import Chunk

logger = get_logger(__name__)

# Gemini embedding dimensions for text-embedding-004
EMBEDDING_DIMS = 768
# Maximum chunks per batch (Gemini API limit)
GEMINI_BATCH_SIZE = 100
OPENAI_BATCH_SIZE = 100


class EmbedderError(Exception):
    """Raised when embedding generation fails across all providers."""

    pass


class GeminiEmbedder:
    """Async embedding client using Google Gemini text-embedding-004."""

    def __init__(self):
        self._client = None

    def _get_client(self):
        if self._client is None:
            import google.generativeai as genai

            genai.configure(api_key=settings.gemini_api_key)
            self._client = genai
        return self._client

    @retry(
        retry=retry_if_exception_type(Exception),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Embed a batch of texts. Returns list of float vectors."""
        if not texts:
            return []

        genai = self._get_client()
        loop = asyncio.get_event_loop()

        def _sync_embed():
            result = genai.embed_content(
                model=settings.gemini_embed_model,
                content=texts,
                task_type="RETRIEVAL_DOCUMENT",
            )
            return (
                result["embedding"]
                if len(texts) == 1
                else [r for r in result["embedding"]]
            )

        try:
            embeddings = await loop.run_in_executor(None, _sync_embed)
            if not isinstance(embeddings[0], list):
                embeddings = [embeddings]  # single text case
            return embeddings
        except Exception as e:
            logger.warning(
                "Gemini embedding failed", error=str(e), batch_size=len(texts)
            )
            raise


class OpenAIEmbedder:
    """Async embedding client using OpenAI text-embedding-3-small (fallback)."""

    def __init__(self):
        self._client = None

    def _get_client(self):
        if self._client is None:
            from openai import AsyncOpenAI

            self._client = AsyncOpenAI(api_key=settings.openai_api_key)
        return self._client

    @retry(
        retry=retry_if_exception_type(Exception),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def embed_batch(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []

        client = self._get_client()
        response = await client.embeddings.create(
            model=settings.openai_embed_model,
            input=texts,
            dimensions=EMBEDDING_DIMS,
        )
        return [item.embedding for item in response.data]


class HybridEmbedder:
    """
    Embedding manager that tries Gemini first, falls back to OpenAI.
    Handles batching, rate limiting, and per-chunk error tracking.
    """

    def __init__(self):
        self._gemini = GeminiEmbedder()
        self._openai = OpenAIEmbedder()
        self._primary = settings.llm_primary_provider
        self._fallback = settings.llm_fallback_provider

    async def embed_chunks(self, chunks: List[Chunk]) -> List[Chunk]:
        """
        Generate embeddings for all chunks in-place.
        Batches requests, tracks which model was used.
        Returns chunks with `embedding` populated.
        """
        if not chunks:
            return chunks

        texts = [chunk.text for chunk in chunks]
        batch_size = GEMINI_BATCH_SIZE

        all_embeddings: List[Optional[List[float]]] = [None] * len(texts)
        failed_indices: List[int] = list(range(len(texts)))

        # Process in batches using primary provider
        for start in range(0, len(texts), batch_size):
            batch_indices = list(range(start, min(start + batch_size, len(texts))))
            batch_texts = [texts[i] for i in batch_indices]

            try:
                if self._primary == "gemini":
                    batch_embeddings = await self._gemini.embed_batch(batch_texts)
                else:
                    batch_embeddings = await self._openai.embed_batch(batch_texts)

                for local_i, global_i in enumerate(batch_indices):
                    all_embeddings[global_i] = batch_embeddings[local_i]
                    if global_i in failed_indices:
                        failed_indices.remove(global_i)

                logger.info(
                    "Batch embedded",
                    provider=self._primary,
                    batch_start=start,
                    batch_size=len(batch_texts),
                )
                # Rate limit: small delay between batches
                await asyncio.sleep(0.1)

            except Exception as e:
                logger.warning(
                    "Primary embedder failed for batch, will retry with fallback",
                    provider=self._primary,
                    batch_start=start,
                    error=str(e),
                )

        # Retry failed batches with fallback provider
        if failed_indices:
            logger.info(
                "Retrying failed chunks with fallback embedder",
                count=len(failed_indices),
            )
            retry_texts = [texts[i] for i in failed_indices]
            try:
                if self._fallback == "openai":
                    fallback_embeddings = await self._openai.embed_batch(retry_texts)
                else:
                    fallback_embeddings = await self._gemini.embed_batch(retry_texts)

                for local_i, global_i in enumerate(failed_indices):
                    all_embeddings[global_i] = fallback_embeddings[local_i]
            except Exception as e:
                logger.error(
                    "Fallback embedder also failed",
                    error=str(e),
                    indices=failed_indices,
                )

        # Assign embeddings back to chunks
        for i, chunk in enumerate(chunks):
            if all_embeddings[i] is not None:
                chunk.metadata["embedding"] = all_embeddings[i]
                chunk.metadata["embedding_model"] = settings.gemini_embed_model
            else:
                logger.error("Chunk has no embedding", chunk_id=chunk.chunk_id)

        embedded_count = sum(1 for e in all_embeddings if e is not None)
        logger.info(
            "Embedding complete",
            total=len(chunks),
            embedded=embedded_count,
            failed=len(chunks) - embedded_count,
        )
        return chunks

    async def embed_query(self, query: str) -> List[float]:
        """
        Embed a user query for similarity search.
        Uses RETRIEVAL_QUERY task type for Gemini (better retrieval performance).
        """
        try:
            if self._primary == "gemini":
                import google.generativeai as genai

                genai.configure(api_key=settings.gemini_api_key)
                loop = asyncio.get_event_loop()
                result = await loop.run_in_executor(
                    None,
                    lambda: genai.embed_content(
                        model=settings.gemini_embed_model,
                        content=query,
                        task_type="RETRIEVAL_QUERY",
                    ),
                )
                embedding = result["embedding"]
                return embedding if isinstance(embedding[0], float) else embedding[0]
            else:
                results = await self._openai.embed_batch([query])
                return results[0]
        except Exception as e:
            logger.warning(
                "Primary query embedding failed, using fallback", error=str(e)
            )
            if self._fallback == "openai":
                results = await self._openai.embed_batch([query])
                return results[0]
            else:
                results = await self._gemini.embed_batch([query])
                return results[0]


# Module-level singleton
_embedder: Optional[HybridEmbedder] = None


def get_embedder() -> HybridEmbedder:
    global _embedder
    if _embedder is None:
        _embedder = HybridEmbedder()
    return _embedder
