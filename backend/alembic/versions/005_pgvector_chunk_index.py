"""Add the shared-key pgvector chunk index used by graph and vector retrieval.

Revision ID: 005
Revises: 004
"""

from alembic import op

revision = "005"
down_revision = "004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")
    op.execute("""
        CREATE TABLE vector_chunks (
            chunk_id varchar(64) PRIMARY KEY,
            document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            version_id uuid NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            section_path text NOT NULL DEFAULT '',
            document_date date,
            entity_ids jsonb NOT NULL DEFAULT '[]'::jsonb,
            text text NOT NULL,
            sensitivity_label varchar(32) NOT NULL DEFAULT 'internal',
            role_tags text[] NOT NULL DEFAULT ARRAY['viewer']::text[],
            tags text[] NOT NULL DEFAULT ARRAY[]::text[],
            metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
            embedding vector(384) NOT NULL,
            indexed_at timestamptz NOT NULL DEFAULT now()
        );
    """)
    op.execute("CREATE INDEX ix_vector_chunks_tenant_version ON vector_chunks (tenant_id, version_id);")
    op.execute("CREATE INDEX ix_vector_chunks_entity_ids ON vector_chunks USING gin (entity_ids);")
    op.execute("""
        CREATE INDEX ix_vector_chunks_embedding_hnsw ON vector_chunks
        USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS vector_chunks;")
