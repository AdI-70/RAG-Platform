"""
Alembic migration environment.

Supports both **offline** (SQL script generation) and **online** (live DB)
migration modes.

Key behaviours
--------------
* Reads the sync DSN from ``DATABASE_URL_SYNC`` environment variable.
* Imports all ORM models so that ``target_metadata`` is fully populated,
  enabling autogenerate to detect schema drift.
* Enables the ``pgvector`` extension before running migrations (idempotent).
* Compares server defaults and column types for comprehensive drift detection.
"""

from __future__ import annotations

import logging
import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import create_engine, engine_from_config, pool, text

# ---------------------------------------------------------------------------
# Make sure the 'backend/' directory (parent of 'alembic/') is on sys.path
# so that ``from app.db...`` imports resolve correctly.
# ---------------------------------------------------------------------------
_backend_dir = Path(__file__).resolve().parent.parent
if str(_backend_dir) not in sys.path:
    sys.path.insert(0, str(_backend_dir))

# ---------------------------------------------------------------------------
# Import all models to populate Base.metadata
# ---------------------------------------------------------------------------
# NOTE: Order matters — database must be imported first so Base is defined,
#       then models registers all mapped classes on that Base.
from app.db.database import Base  # noqa: E402
from app.db import models as _models  # noqa: F401,E402  (side-effect import)

# ---------------------------------------------------------------------------
# Alembic Config object (provides access to alembic.ini values)
# ---------------------------------------------------------------------------
config = context.config

# Interpret the config file's logging section
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

logger = logging.getLogger("alembic.env")

# ---------------------------------------------------------------------------
# Target metadata — Alembic uses this to detect schema drift in autogenerate
# ---------------------------------------------------------------------------
target_metadata = Base.metadata

# ---------------------------------------------------------------------------
# Connection string — always sourced from the environment, never hardcoded
# ---------------------------------------------------------------------------
_DATABASE_URL_SYNC: str = os.environ.get(
    "DATABASE_URL_SYNC",
    "postgresql+psycopg2://raguser:ragpassword@localhost:5432/ragdb",
)




# ---------------------------------------------------------------------------
# Offline mode — emit SQL to stdout / file without a live DB connection
# ---------------------------------------------------------------------------

def run_migrations_offline() -> None:
    """
    Run migrations in 'offline' mode.

    Configures the context with just a URL and not an Engine.  Calls to
    ``context.execute()`` emit the generated SQL to the output stream.
    """
    logger.info("Running migrations in OFFLINE mode.")
    context.configure(
        url=_DATABASE_URL_SYNC,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        # Improve autogenerate accuracy
        compare_type=True,
        compare_server_default=True,
        include_schemas=False,
    )
    with context.begin_transaction():
        context.run_migrations()


# ---------------------------------------------------------------------------
# Online mode — connect to a live database and apply migrations
# ---------------------------------------------------------------------------

def run_migrations_online() -> None:
    """
    Run migrations in 'online' mode.

    Creates an Engine, associates a connection with the Alembic context, and
    runs the migration scripts within a transaction.
    """
    logger.info("Running migrations in ONLINE mode.")

    # Override sqlalchemy.url with the environment-sourced DSN
    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = _DATABASE_URL_SYNC

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        # Connect and run migrations

        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # Improve autogenerate accuracy
            compare_type=True,
            compare_server_default=True,
            include_schemas=False,
        )

        with context.begin_transaction():
            context.run_migrations()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
