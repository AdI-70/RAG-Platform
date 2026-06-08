"""
Optimize vector search with HNSW index — revision 002.

Migrates the pgvector index on document_chunks.embedding from IVFFlat to HNSW.
HNSW (Hierarchical Navigable Small World) provides superior performance
and recall at scale, with lower latency per query, at the cost of slightly
slower build times and higher memory usage.
"""

from __future__ import annotations

from alembic import op

# ---------------------------------------------------------------------------
# Revision identifiers
# ---------------------------------------------------------------------------
revision: str = "003"
down_revision: str | None = "002"
branch_labels: str | None = None
depends_on: str | None = None

# ===========================================================================
# UPGRADE
# ===========================================================================

def upgrade() -> None:
    # Drop the old ivfflat index
    op.execute("DROP INDEX IF EXISTS ix_chunks_embedding_ivfflat;")

    # Create the new hnsw index
    # m = max number of connections per layer (default 16)
    # ef_construction = size of the dynamic candidate list for index construction (default 64)
    op.execute(
        "CREATE INDEX ix_chunks_embedding_hnsw "
        "ON document_chunks "
        "USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 64);"
    )

# ===========================================================================
# DOWNGRADE
# ===========================================================================

def downgrade() -> None:
    # Revert back to ivfflat
    op.execute("DROP INDEX IF EXISTS ix_chunks_embedding_hnsw;")

    op.execute(
        "CREATE INDEX ix_chunks_embedding_ivfflat "
        "ON document_chunks "
        "USING ivfflat (embedding vector_cosine_ops) "
        "WITH (lists = 100);"
    )
