"""The pgvector index sharing stable chunk IDs with Qdrant and Neo4j evidence."""

import json
from datetime import date
from typing import Any, Iterable, Optional

from sqlalchemy import text

from app.core.config import settings
from app.core.logging import get_logger
from app.db.database import sync_engine
from app.ingestion.chunker import Chunk

logger = get_logger(__name__)


def vector_literal(values: list[float]) -> str:
    """Render a pgvector literal from trusted, locally generated floats only."""
    if len(values) != settings.embedding_dimensions:
        raise ValueError(f"Expected {settings.embedding_dimensions} embedding dimensions, got {len(values)}")
    return "[" + ",".join(str(float(value)) for value in values) + "]"


class PgVectorIndexer:
    """Idempotent pgvector writes. `chunk_id` is deliberately the primary key."""

    def upsert_chunks(
        self,
        chunks: Iterable[Chunk],
        *,
        entity_ids_by_chunk: dict[str, set[str]],
        document_date: Optional[date],
        sensitivity_label: str,
        role_tags: list[str],
        tags: list[str],
    ) -> int:
        rows = []
        for chunk in chunks:
            embedding = chunk.metadata.get("embedding")
            if embedding is None:
                logger.warning("Skipping pgvector write without embedding", chunk_id=chunk.chunk_id)
                continue
            rows.append({
                "chunk_id": chunk.chunk_id,
                "document_id": chunk.document_id,
                "version_id": chunk.version_id,
                "tenant_id": chunk.tenant_id,
                "section_path": chunk.section_title or "",
                "document_date": document_date,
                "entity_ids": json.dumps(list(entity_ids_by_chunk.get(chunk.chunk_id, set()))),
                "text": chunk.text,
                "sensitivity_label": sensitivity_label,
                "role_tags": role_tags,
                "tags": tags,
                "metadata": json.dumps({key: value for key, value in chunk.metadata.items() if key != "embedding"}),
                "embedding": vector_literal(embedding),
            })
        if not rows:
            return 0

        statement = text("""
            INSERT INTO vector_chunks (
                chunk_id, document_id, version_id, tenant_id, section_path, document_date,
                entity_ids, text, sensitivity_label, role_tags, tags, metadata, embedding
            ) VALUES (
                :chunk_id, CAST(:document_id AS uuid), CAST(:version_id AS uuid), CAST(:tenant_id AS uuid),
                :section_path, :document_date, CAST(:entity_ids AS jsonb), :text, :sensitivity_label,
                CAST(:role_tags AS text[]), CAST(:tags AS text[]), CAST(:metadata AS jsonb), CAST(:embedding AS vector)
            )
            ON CONFLICT (chunk_id) DO UPDATE SET
                document_id = EXCLUDED.document_id,
                version_id = EXCLUDED.version_id,
                tenant_id = EXCLUDED.tenant_id,
                section_path = EXCLUDED.section_path,
                document_date = EXCLUDED.document_date,
                entity_ids = EXCLUDED.entity_ids,
                text = EXCLUDED.text,
                sensitivity_label = EXCLUDED.sensitivity_label,
                role_tags = EXCLUDED.role_tags,
                tags = EXCLUDED.tags,
                metadata = EXCLUDED.metadata,
                embedding = EXCLUDED.embedding,
                indexed_at = now()
        """)
        with sync_engine.begin() as connection:
            connection.execute(statement, rows)
        logger.info("pgvector chunks stored", count=len(rows))
        return len(rows)

    def delete_version(self, version_id: str) -> None:
        with sync_engine.begin() as connection:
            connection.execute(text("DELETE FROM vector_chunks WHERE version_id = CAST(:version_id AS uuid)"), {"version_id": version_id})


class PgVectorSearcher:
    """HNSW-backed vector retrieval with tenant, role, and sensitivity filters."""

    async def search(
        self,
        *,
        query_embedding: list[float],
        tenant_id: str,
        allowed_roles: list[str],
        sensitivity_labels: list[str],
        top_k: int,
    ):
        from app.retrieval.search import RetrievalCandidate

        statement = text("""
            SELECT chunk_id, document_id::text, version_id::text, tenant_id::text, text,
                   section_path, document_date, entity_ids, metadata,
                   1 - (embedding <=> CAST(:embedding AS vector)) AS score
            FROM vector_chunks
            WHERE tenant_id = CAST(:tenant_id AS uuid)
              AND role_tags && CAST(:roles AS text[])
              AND sensitivity_label = ANY(CAST(:labels AS text[]))
            ORDER BY embedding <=> CAST(:embedding AS vector)
            LIMIT :top_k
        """)
        try:
            with sync_engine.begin() as connection:
                connection.execute(text("SELECT set_config('hnsw.ef_search', :ef_search, true)"), {"ef_search": str(settings.pgvector_hnsw_ef_search)})
                records = connection.execute(statement, {
                    "embedding": vector_literal(query_embedding), "tenant_id": tenant_id,
                    "roles": allowed_roles or ["viewer"], "labels": sensitivity_labels,
                    "top_k": top_k,
                }).mappings().all()
        except Exception as exc:
            logger.warning("pgvector search unavailable", error=str(exc))
            return []
        return [RetrievalCandidate(
            chunk_id=row["chunk_id"], document_id=row["document_id"], version_id=row["version_id"],
            tenant_id=row["tenant_id"], text=row["text"], section_title=row["section_path"],
            page_number=None, score=float(row["score"]), source="pgvector",
            metadata={**(row["metadata"] or {}), "entity_ids": row["entity_ids"] or [], "document_date": str(row["document_date"] or "")},
            role_tags=[],
        ) for row in records]

    async def chunks_by_ids(
        self, chunk_ids: list[str], tenant_id: str, allowed_roles: list[str], sensitivity_labels: list[str]
    ):
        from sqlalchemy import bindparam
        from app.retrieval.search import RetrievalCandidate

        if not chunk_ids:
            return []
        statement = text("""
            SELECT chunk_id, document_id::text, version_id::text, tenant_id::text, text,
                   section_path, entity_ids, metadata
            FROM vector_chunks
            WHERE tenant_id = CAST(:tenant_id AS uuid)
              AND role_tags && CAST(:roles AS text[])
              AND sensitivity_label = ANY(CAST(:labels AS text[]))
              AND chunk_id IN :chunk_ids
        """).bindparams(bindparam("chunk_ids", expanding=True))
        try:
            with sync_engine.begin() as connection:
                records = connection.execute(statement, {"tenant_id": tenant_id, "roles": allowed_roles or ["viewer"], "labels": sensitivity_labels, "chunk_ids": chunk_ids}).mappings().all()
        except Exception as exc:
            logger.warning("pgvector graph-evidence lookup unavailable", error=str(exc))
            return []
        return [RetrievalCandidate(
            chunk_id=row["chunk_id"], document_id=row["document_id"], version_id=row["version_id"], tenant_id=row["tenant_id"],
            text=row["text"], section_title=row["section_path"], page_number=None, score=1.0, source="graph",
            metadata={**(row["metadata"] or {}), "entity_ids": row["entity_ids"] or []}, role_tags=[],
        ) for row in records]


_pgvector_indexer: Optional[PgVectorIndexer] = None
_pgvector_searcher: Optional[PgVectorSearcher] = None


def get_pgvector_indexer() -> PgVectorIndexer:
    global _pgvector_indexer
    if _pgvector_indexer is None:
        _pgvector_indexer = PgVectorIndexer()
    return _pgvector_indexer


def get_pgvector_searcher() -> PgVectorSearcher:
    global _pgvector_searcher
    if _pgvector_searcher is None:
        _pgvector_searcher = PgVectorSearcher()
    return _pgvector_searcher
