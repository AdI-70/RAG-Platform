"""
Initial schema migration — revision 001.

Creates all platform tables from scratch, including:
- pgvector extension
- All ORM-backed tables (tenants, users, roles, …, eval_runs)
- All composite and single-column indexes
- ivfflat ANN index on ``document_chunks.embedding``
- Seed data: default tenant + five built-in roles

Downgrade drops every table and the pgvector extension (destructive —
ensure you have a backup before downgrading production).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# ---------------------------------------------------------------------------
# Revision identifiers
# ---------------------------------------------------------------------------
revision: str = "001"
down_revision = None        # This is the first migration
branch_labels = None
depends_on = None

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
_NOW = datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid.uuid4())


# ===========================================================================
# UPGRADE
# ===========================================================================


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 0. pgvector extension
    # ------------------------------------------------------------------
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")

    # ------------------------------------------------------------------
    # 1. tenants
    # ------------------------------------------------------------------
    op.create_table(
        "tenants",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
    )
    op.create_index("ix_tenants_name", "tenants", ["name"], unique=True)

    # ------------------------------------------------------------------
    # 2. roles
    # ------------------------------------------------------------------
    op.create_table(
        "roles",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "permissions",
            postgresql.JSON(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
    )
    op.create_index("ix_roles_name", "roles", ["name"], unique=True)

    # ------------------------------------------------------------------
    # 3. users
    # ------------------------------------------------------------------
    op.create_table(
        "users",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("hashed_password", sa.String(255), nullable=True),
        sa.Column("google_id", sa.String(255), nullable=True),
        sa.Column("full_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("is_superuser", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_login", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_users_google_id", "users", ["google_id"], unique=True)
    op.create_index("ix_users_tenant_id", "users", ["tenant_id"])
    op.create_index("ix_users_tenant_email", "users", ["tenant_id", "email"])

    # ------------------------------------------------------------------
    # 4. user_roles
    # ------------------------------------------------------------------
    op.create_table(
        "user_roles",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "role_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("roles.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "granted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "granted_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.UniqueConstraint("user_id", "role_id", name="uq_user_roles_user_role"),
    )

    # ------------------------------------------------------------------
    # 5. documents
    # ------------------------------------------------------------------
    op.create_table(
        "documents",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("source_path", sa.Text(), nullable=False),
        sa.Column("file_type", sa.String(32), nullable=False),
        sa.Column(
            "sensitivity_label",
            sa.String(32),
            nullable=False,
            server_default="internal",
        ),
        sa.Column("current_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column(
            "tags",
            postgresql.JSON(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
    )
    op.create_index("ix_documents_tenant_id", "documents", ["tenant_id"])
    op.create_index(
        "ix_documents_tenant_sensitivity",
        "documents",
        ["tenant_id", "sensitivity_label"],
    )
    op.create_index(
        "ix_documents_tenant_created", "documents", ["tenant_id", "created_at"]
    )

    # ------------------------------------------------------------------
    # 6. document_versions
    # ------------------------------------------------------------------
    op.create_table(
        "document_versions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column(
            "status", sa.String(32), nullable=False, server_default="pending"
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "ingested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "embedding_model", sa.String(128), nullable=False, server_default=""
        ),
        sa.Column("chunk_count", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint(
            "document_id", "version_number", name="uq_doc_version"
        ),
    )
    op.create_index(
        "ix_doc_versions_document_id", "document_versions", ["document_id"]
    )
    op.create_index(
        "ix_doc_versions_content_hash", "document_versions", ["content_hash"]
    )

    # ------------------------------------------------------------------
    # 7. document_chunks  (pgvector column)
    # ------------------------------------------------------------------
    op.create_table(
        "document_chunks",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("document_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("section_title", sa.String(512), nullable=True),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("char_start", sa.Integer(), nullable=False),
        sa.Column("char_end", sa.Integer(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("content_hash", sa.String(64), nullable=False),
        # pgvector column — DDL emitted as raw SQL because SA doesn't know
        # the 'vector' type natively without the pgvector extension installed.
        sa.Column(
            "embedding",
            sa.Text(),  # placeholder; replaced by raw DDL below
            nullable=True,
        ),
        sa.Column(
            "metadata",
            postgresql.JSON(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )

    # Replace the placeholder TEXT column with the real vector(768) type
    op.execute(
        "ALTER TABLE document_chunks "
        "ALTER COLUMN embedding TYPE vector(768) "
        "USING NULL::vector;"
    )

    op.create_index(
        "ix_chunks_tenant_document", "document_chunks", ["tenant_id", "document_id"]
    )
    op.create_index("ix_chunks_version", "document_chunks", ["version_id"])
    op.create_index(
        "ix_chunks_document_chunk_index",
        "document_chunks",
        ["document_id", "chunk_index"],
    )

    # IVFFlat ANN index for cosine-similarity vector search.
    # ``lists = 100`` is a good starting point for up to ~1 M vectors;
    # increase proportionally with dataset size (rule of thumb: sqrt(n_rows)).
    op.execute(
        "CREATE INDEX ix_chunks_embedding_ivfflat "
        "ON document_chunks "
        "USING ivfflat (embedding vector_cosine_ops) "
        "WITH (lists = 100);"
    )

    # ------------------------------------------------------------------
    # 8. acl_mappings
    # ------------------------------------------------------------------
    op.create_table(
        "acl_mappings",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role_name", sa.String(64), nullable=False),
        sa.Column("permission", sa.String(32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "document_id",
            "role_name",
            "permission",
            name="uq_acl_doc_role_perm",
        ),
    )
    op.create_index("ix_acl_document_id", "acl_mappings", ["document_id"])
    op.create_index("ix_acl_tenant_id", "acl_mappings", ["tenant_id"])
    op.create_index(
        "ix_acl_document_role", "acl_mappings", ["document_id", "role_name"]
    )

    # ------------------------------------------------------------------
    # 9. ingestion_jobs
    # ------------------------------------------------------------------
    op.create_table(
        "ingestion_jobs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("document_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "status", sa.String(32), nullable=False, server_default="queued"
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "error_details",
            postgresql.JSON(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "chunks_processed", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("celery_task_id", sa.String(255), nullable=True),
    )
    op.create_index("ix_ingestion_jobs_document", "ingestion_jobs", ["document_id"])
    op.create_index(
        "ix_ingestion_jobs_tenant_status",
        "ingestion_jobs",
        ["tenant_id", "status"],
    )
    op.create_index(
        "ix_ingestion_jobs_celery_task", "ingestion_jobs", ["celery_task_id"]
    )

    # ------------------------------------------------------------------
    # 10. audit_logs
    # ------------------------------------------------------------------
    op.create_table(
        "audit_logs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("query_text", sa.Text(), nullable=True),
        sa.Column(
            "document_ids_accessed",
            postgresql.JSON(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column("answer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("llm_model", sa.String(128), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("tokens_used", sa.Integer(), nullable=True),
        sa.Column("cost_usd", sa.Float(), nullable=True),
        sa.Column("ip_address", sa.String(45), nullable=True),
        sa.Column("user_agent", sa.String(512), nullable=True),
        sa.Column(
            "timestamp",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_audit_user_id", "audit_logs", ["user_id"])
    op.create_index("ix_audit_tenant_id", "audit_logs", ["tenant_id"])
    op.create_index("ix_audit_action", "audit_logs", ["action"])
    op.create_index("ix_audit_timestamp", "audit_logs", ["timestamp"])
    op.create_index(
        "ix_audit_user_tenant_ts",
        "audit_logs",
        ["user_id", "tenant_id", "timestamp"],
    )
    op.create_index("ix_audit_answer_id", "audit_logs", ["answer_id"])

    # ------------------------------------------------------------------
    # 11. answers
    # ------------------------------------------------------------------
    op.create_table(
        "answers",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "audit_log_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("audit_logs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("query_text", sa.Text(), nullable=False),
        sa.Column("answer_text", sa.Text(), nullable=False),
        sa.Column(
            "citations",
            postgresql.JSON(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column("retrieval_score", sa.Float(), nullable=True),
        sa.Column("grounded", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("model_used", sa.String(128), nullable=False),
        sa.Column(
            "prompt_tokens", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "completion_tokens", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_answers_user_tenant", "answers", ["user_id", "tenant_id"]
    )
    op.create_index("ix_answers_created", "answers", ["created_at"])
    op.create_index("ix_answers_audit_log_id", "answers", ["audit_log_id"])

    # ------------------------------------------------------------------
    # 12. feedback_records
    # ------------------------------------------------------------------
    op.create_table(
        "feedback_records",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "answer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("answers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("is_hallucination", sa.Boolean(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_feedback_answer", "feedback_records", ["answer_id"])
    op.create_index("ix_feedback_user", "feedback_records", ["user_id"])

    # ------------------------------------------------------------------
    # 13. eval_runs
    # ------------------------------------------------------------------
    op.create_table(
        "eval_runs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("dataset_version", sa.String(128), nullable=False),
        sa.Column("retrieval_recall_at_5", sa.Float(), nullable=False),
        sa.Column("citation_precision", sa.Float(), nullable=False),
        sa.Column("grounded_answer_rate", sa.Float(), nullable=False),
        sa.Column("hallucination_rate", sa.Float(), nullable=False),
        sa.Column("refusal_correctness", sa.Float(), nullable=False),
        sa.Column("p50_latency_ms", sa.Float(), nullable=False),
        sa.Column("p95_latency_ms", sa.Float(), nullable=False),
        sa.Column("avg_cost_usd", sa.Float(), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column(
            "failure_reasons",
            postgresql.JSON(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "run_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("run_by", sa.String(255), nullable=True),
        sa.Column("commit_sha", sa.String(40), nullable=True),
    )
    op.create_index("ix_eval_runs_run_at", "eval_runs", ["run_at"])
    op.create_index("ix_eval_runs_passed", "eval_runs", ["passed"])

    # ------------------------------------------------------------------
    # 14. Seed data
    # ------------------------------------------------------------------
    _seed_roles()
    _seed_default_tenant()


# ---------------------------------------------------------------------------
# Seed helpers
# ---------------------------------------------------------------------------

def _seed_roles() -> None:
    """Insert the five built-in platform roles."""
    roles_table = sa.table(
        "roles",
        sa.column("id", postgresql.UUID(as_uuid=True)),
        sa.column("name", sa.String),
        sa.column("description", sa.Text),
        sa.column("permissions", postgresql.JSON),
    )

    roles_data = [
        {
            "id": uuid.UUID("00000000-0000-0000-0000-000000000001"),
            "name": "viewer",
            "description": "Read-only access to permitted documents.",
            "permissions": ["documents:read", "answers:read"],
        },
        {
            "id": uuid.UUID("00000000-0000-0000-0000-000000000002"),
            "name": "editor",
            "description": "Upload and manage documents within their tenant.",
            "permissions": [
                "documents:read",
                "documents:write",
                "documents:delete",
                "answers:read",
            ],
        },
        {
            "id": uuid.UUID("00000000-0000-0000-0000-000000000003"),
            "name": "admin",
            "description": "Full tenant administration including ACL management.",
            "permissions": [
                "documents:read",
                "documents:write",
                "documents:delete",
                "answers:read",
                "admin:acl",
                "admin:users",
                "admin:roles",
            ],
        },
        {
            "id": uuid.UUID("00000000-0000-0000-0000-000000000004"),
            "name": "sre",
            "description": "Site reliability: read-only access to all telemetry and audit logs.",
            "permissions": [
                "audit_logs:read",
                "eval_runs:read",
                "ingestion_jobs:read",
                "documents:read",
            ],
        },
        {
            "id": uuid.UUID("00000000-0000-0000-0000-000000000005"),
            "name": "security",
            "description": "Security team: full audit log and ACL visibility.",
            "permissions": [
                "audit_logs:read",
                "audit_logs:export",
                "admin:acl",
                "documents:read",
            ],
        },
    ]

    op.bulk_insert(roles_table, roles_data)


def _seed_default_tenant() -> None:
    """Insert the built-in 'default' tenant."""
    tenants_table = sa.table(
        "tenants",
        sa.column("id", postgresql.UUID(as_uuid=True)),
        sa.column("name", sa.String),
        sa.column("is_active", sa.Boolean),
    )

    op.bulk_insert(
        tenants_table,
        [
            {
                "id": uuid.UUID("00000000-0000-0000-0000-000000000000"),
                "name": "default",
                "is_active": True,
            }
        ],
    )


# ===========================================================================
# DOWNGRADE  (destructive — backup before running against production)
# ===========================================================================


def downgrade() -> None:
    # Drop tables in reverse FK dependency order
    op.drop_table("eval_runs")
    op.drop_table("feedback_records")
    op.drop_table("answers")
    op.drop_table("audit_logs")
    op.drop_table("ingestion_jobs")
    op.drop_table("acl_mappings")
    op.drop_table("document_chunks")
    op.drop_table("document_versions")
    op.drop_table("documents")
    op.drop_table("user_roles")
    op.drop_table("users")
    op.drop_table("roles")
    op.drop_table("tenants")

    # Remove pgvector extension last
    op.execute("DROP EXTENSION IF EXISTS vector;")
