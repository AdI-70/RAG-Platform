"""
Drop pgvector extension and embedding column — revision 004.

Migrates the platform away from pgvector to Qdrant for vector storage.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# ---------------------------------------------------------------------------
# Revision identifiers
# ---------------------------------------------------------------------------
revision: str = "004"
down_revision: str | None = "003"
branch_labels: str | None = None
depends_on: str | None = None

# ===========================================================================
# UPGRADE
# ===========================================================================

def upgrade() -> None:
    # Drop the hnsw index
    op.execute("DROP INDEX IF EXISTS ix_chunks_embedding_hnsw;")

    # Drop the embedding column
    op.drop_column('document_chunks', 'embedding')

    # Drop the pgvector extension
    op.execute("DROP EXTENSION IF EXISTS vector CASCADE;")

# ===========================================================================
# DOWNGRADE
# ===========================================================================

def downgrade() -> None:
    # Re-enable pgvector
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")

    # Re-add embedding column
    op.execute("ALTER TABLE document_chunks ADD COLUMN embedding vector(768);")

    # Re-add hnsw index
    op.execute(
        "CREATE INDEX ix_chunks_embedding_hnsw "
        "ON document_chunks "
        "USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 64);"
    )
