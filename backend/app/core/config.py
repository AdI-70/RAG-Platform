"""
Core configuration management using Pydantic Settings.
All settings are loaded from environment variables (with .env file support).
"""

from functools import lru_cache
from typing import List, Optional
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Application ──────────────────────────────────────────────
    app_name: str = "RAG Platform"
    app_env: str = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    allowed_origins: List[str] = ["http://localhost:3000", "http://localhost:5173"]

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, v):
        if isinstance(v, str):
            return [origin.strip() for origin in v.split(",")]
        return v

    # ── Database ─────────────────────────────────────────────────
    database_url: str = (
        "postgresql+asyncpg://raguser:ragpassword@localhost:5432/ragplatform"
    )
    database_url_sync: str = (
        "postgresql://raguser:ragpassword@localhost:5432/ragplatform"
    )
    db_pool_size: int = 50
    db_max_overflow: int = 100
    db_pool_timeout: int = 60

    # ── Redis ─────────────────────────────────────────────────────
    redis_url: str = "redis://localhost:6379/0"
    redis_cache_ttl: int = 3600

    # ── Elasticsearch ─────────────────────────────────────────────
    elasticsearch_url: str = "http://localhost:9200"
    elasticsearch_index: str = "rag_chunks"

    # ── LLM Providers ────────────────────────────────────────────
    gemini_api_key: str = ""
    openai_api_key: str = ""
    llm_primary_provider: str = "gemini"  # "gemini" | "openai"
    llm_fallback_provider: str = "openai"
    gemini_embed_model: str = "models/text-embedding-004"
    gemini_gen_model: str = "gemini-1.5-flash"
    gemini_pro_model: str = "gemini-1.5-pro"
    openai_gen_model: str = "gpt-4o-mini"
    openai_embed_model: str = "text-embedding-3-small"
    ollama_base_url: str = "http://ollama:11434"
    ollama_gen_model: str = "llava"
    ollama_embed_model: str = "nomic-embed-text"
    embedding_dimensions: int = 768  # text-embedding-004 output dims

    # ── Auth ─────────────────────────────────────────────────────
    secret_key: str = "change-me-in-production"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 30
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/v1/auth/google/callback"

    # ── Object Storage ────────────────────────────────────────────
    storage_backend: str = "local"  # "local" | "s3" | "gcs"
    storage_local_path: str = "./storage"
    s3_bucket: str = ""
    s3_region: str = "us-east-1"
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    gcs_bucket: str = ""
    gcp_project_id: str = ""

    # ── Retrieval ─────────────────────────────────────────────────
    bm25_top_k: int = 20
    vector_top_k: int = 20
    rerank_top_k: int = 5
    hybrid_bm25_weight: float = 0.4
    hybrid_vector_weight: float = 0.6
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    reranker_min_score: float = 0.3
    reranker_batch_size: int = 32

    # ── Security ──────────────────────────────────────────────────
    max_query_length: int = 2000
    max_file_size_mb: int = 50
    allowed_file_types: List[str] = ["pdf", "docx", "md", "txt", "html", "yaml", "yml"]

    @field_validator("allowed_file_types", mode="before")
    @classmethod
    def parse_file_types(cls, v):
        if isinstance(v, str):
            return [ft.strip() for ft in v.split(",")]
        return v

    # ── Observability ─────────────────────────────────────────────
    otel_service_name: str = "rag-platform"
    otel_exporter_otlp_endpoint: str = ""
    prometheus_port: int = 8001
    log_level: str = "INFO"

    @model_validator(mode="after")
    def validate_provider_keys(self) -> "Settings":
        """Warn if primary LLM provider has no key."""
        if self.llm_primary_provider == "gemini" and not self.gemini_api_key:
            import warnings

            warnings.warn(
                "GEMINI_API_KEY is not set but gemini is the primary provider"
            )
        if self.llm_primary_provider == "openai" and not self.openai_api_key:
            import warnings

            warnings.warn(
                "OPENAI_API_KEY is not set but openai is the primary provider"
            )
        return self

    @property
    def max_file_size_bytes(self) -> int:
        return self.max_file_size_mb * 1024 * 1024

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache()
def get_settings() -> Settings:
    """Cached settings singleton."""
    return Settings()


# Module-level singleton for convenience imports
settings = get_settings()
