"""
SQLAlchemy async database engine, session factory, and initialization utilities.
"""

import asyncio
from typing import AsyncGenerator

from sqlalchemy import text, event
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy import create_engine

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class Base(DeclarativeBase):
    """Declarative base for all SQLAlchemy models."""

    pass


# ── Async engine (used by FastAPI) ────────────────────────────────────────────
async_engine = create_async_engine(
    settings.database_url,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_timeout=settings.db_pool_timeout,
    pool_pre_ping=True,  # test connections before using them
    echo=settings.debug,  # SQL logging in debug mode
)

AsyncSessionLocal = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)

# ── Sync engine (used by Alembic migrations) ─────────────────────────────────
sync_engine = create_engine(
    settings.database_url_sync,
    pool_pre_ping=True,
    echo=settings.debug,
)


# ── Dependency for FastAPI routes ─────────────────────────────────────────────
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency that provides an async database session.
    Rolls back on exception, always closes the session.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# ── Database initialization ───────────────────────────────────────────────────
async def init_db() -> None:
    """
    Initialize the database:
    1. Enable pgvector extension
    2. Create all tables (if not exists)
    3. Seed default roles and tenant if missing
    """
    async with async_engine.begin() as conn:
        # Enable required extensions
        await conn.execute(text('CREATE EXTENSION IF NOT EXISTS "uuid-ossp"'))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))

        # Import models so Base knows about them
        from app.db import models  # noqa: F401

        # Create tables
        await conn.run_sync(Base.metadata.create_all)

    # Seed default data
    await _seed_defaults()
    logger.info("Database initialization complete")


async def _seed_defaults() -> None:
    """Seed default tenant and roles if they don't exist."""
    from uuid import uuid4
    import json

    async with AsyncSessionLocal() as session:
        from app.db.models import Role, Tenant

        # Check if default roles exist
        from sqlalchemy import select

        result = await session.execute(select(Role).limit(1))
        if result.scalars().first() is not None:
            return  # Already seeded

        logger.info("Seeding default roles and tenant")

        # Create default tenant
        default_tenant = Tenant(
            id=uuid4(),
            name="default",
            is_active=True,
        )
        session.add(default_tenant)

        # Create default roles
        default_roles = [
            Role(
                id=uuid4(),
                name="viewer",
                description="Can query documents they have access to",
                permissions=json.dumps(["documents:read", "query:execute"]),
            ),
            Role(
                id=uuid4(),
                name="editor",
                description="Can upload and manage documents",
                permissions=json.dumps(
                    ["documents:read", "documents:write", "query:execute"]
                ),
            ),
            Role(
                id=uuid4(),
                name="admin",
                description="Full access to all documents and user management",
                permissions=json.dumps(
                    [
                        "documents:read",
                        "documents:write",
                        "documents:delete",
                        "query:execute",
                        "users:manage",
                        "acl:manage",
                    ]
                ),
            ),
            Role(
                id=uuid4(),
                name="sre",
                description="SRE team: access to runbooks and incident docs",
                permissions=json.dumps(
                    ["documents:read", "query:execute", "runbooks:access"]
                ),
            ),
            Role(
                id=uuid4(),
                name="security",
                description="Security team: access to security policy documents",
                permissions=json.dumps(
                    [
                        "documents:read",
                        "query:execute",
                        "security_docs:access",
                        "audit_logs:read",
                    ]
                ),
            ),
        ]
        for role in default_roles:
            session.add(role)

        await session.commit()
        logger.info("Default roles and tenant seeded successfully")
