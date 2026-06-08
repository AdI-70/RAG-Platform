#!/bin/sh
# docker-entrypoint.sh — runs Alembic migrations then starts the server.
# This eliminates the need to run "alembic upgrade head" manually.

set -e

echo "🔄  Waiting for PostgreSQL to be ready..."
until pg_isready -h "${POSTGRES_HOST:-postgres}" -U "${POSTGRES_USER:-raguser}" -d "${POSTGRES_DB:-ragplatform}" 2>/dev/null; do
  sleep 1
done
echo "✅  PostgreSQL is ready."

echo "🔄  Running Alembic migrations..."
alembic upgrade head
echo "✅  Migrations complete."

echo "🚀  Starting application..."
exec "$@"
