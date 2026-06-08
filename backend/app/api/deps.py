"""
RAG Platform — FastAPI Dependency Injection
=============================================
Provides reusable dependencies for:
  • Database sessions  (``get_db``)
  • Authentication     (``get_current_user``, ``get_current_active_user``)
  • Authorisation      (``require_role``)
  • Tenant isolation   (``get_tenant_id``)
  • Rate limiting      (``RateLimiter`` – token-bucket, in-memory)
"""

from __future__ import annotations

import time
from collections import defaultdict
from typing import Any, Callable, Dict, Optional, Tuple
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.core.security import verify_token

logger = get_logger(__name__)

# OAuth2 scheme — reads the Bearer token from the Authorization header.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.api_v1_prefix}/auth/login")


# ---------------------------------------------------------------------------
# Database session
# ---------------------------------------------------------------------------


async def get_db() -> AsyncSession:  # type: ignore[misc]
    """Yield an async SQLAlchemy session, rolling back on error.

    Usage::

        @router.get("/items")
        async def list_items(db: AsyncSession = Depends(get_db)):
            ...

    The import of ``AsyncSessionLocal`` is done lazily here to avoid a
    circular import with ``db.database``.
    """
    # Local import to avoid circular dependency at module level
    from app.db.database import AsyncSessionLocal  # type: ignore[import]

    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# ---------------------------------------------------------------------------
# Current-user resolution
# ---------------------------------------------------------------------------


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Decode the JWT and load the corresponding ``User`` from the database.

    Args:
        token: Bearer token extracted from the ``Authorization`` header.
        db:    Async database session.

    Returns:
        Active ``User`` ORM instance.

    Raises:
        HTTPException 401: Invalid or expired token, or user not found.
        HTTPException 403: User account is inactive.
    """
    # Decode & validate JWT — raises 401 internally on failure
    payload = verify_token(token, expected_type="access")
    user_id: Optional[str] = payload.get("sub")

    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token payload is missing subject claim.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Lazy import to avoid circular dependency
    from app.db.models import User  # type: ignore[import]
    from sqlalchemy import select  # noqa: PLC0415

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if user is None:
        logger.warning("Token references non-existent user: sub=%s", user_id)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )

    return user


async def get_current_active_user(
    current_user: Any = Depends(get_current_user),
) -> Any:
    """Convenience dependency — identical to ``get_current_user`` but
    explicitly named to make endpoint signatures self-documenting.

    Args:
        current_user: Resolved by ``get_current_user``.

    Returns:
        Active ``User`` ORM instance.
    """
    return current_user


# ---------------------------------------------------------------------------
# Role-based authorisation
# ---------------------------------------------------------------------------


def require_role(*roles: str) -> Callable[..., Any]:
    """Return a FastAPI dependency that enforces role membership.

    Example::

        @router.delete("/docs/{doc_id}", dependencies=[Depends(require_role("admin", "editor"))])
        async def delete_doc(...):
            ...

    Args:
        *roles: One or more role names; the current user must have **at least
                one** of them.

    Returns:
        A dependency callable that raises 403 when the user lacks the role.
    """

    async def _check_role(
        current_user: Any = Depends(get_current_active_user),
    ) -> Any:
        user_role: str = getattr(current_user, "role", "")
        if user_role not in roles:
            logger.warning(
                "Access denied: user_id=%s user_role=%s required_roles=%s",
                getattr(current_user, "id", "unknown"),
                user_role,
                roles,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"This action requires one of the following roles: "
                    f"{', '.join(roles)}. Your current role is '{user_role}'."
                ),
            )
        return current_user

    return _check_role


# ---------------------------------------------------------------------------
# Tenant isolation
# ---------------------------------------------------------------------------


async def get_tenant_id(
    current_user: Any = Depends(get_current_active_user),
) -> UUID:
    """Extract the tenant UUID from the currently authenticated user.

    Args:
        current_user: Resolved by ``get_current_active_user``.

    Returns:
        The ``tenant_id`` UUID belonging to the authenticated user.

    Raises:
        HTTPException 400: If the user record has no tenant association.
    """
    tenant_id: Optional[UUID] = getattr(current_user, "tenant_id", None)
    if tenant_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User is not associated with any tenant.",
        )
    return tenant_id


# ---------------------------------------------------------------------------
# Rate limiter — token bucket (in-memory)
# ---------------------------------------------------------------------------


class RateLimiter:
    """Simple per-IP token-bucket rate limiter.

    Designed for the query endpoint where AI calls are expensive.
    Default: **30 requests per minute** per IP address.

    This implementation is **single-process only** (in-memory).  For
    multi-worker deployments replace with a Redis-backed implementation.

    Usage::

        rate_limiter = RateLimiter(max_requests=30, window_seconds=60)

        @router.post("/query")
        async def query(
            request: Request,
            _: None = Depends(rate_limiter),
            ...
        ):
            ...
    """

    def __init__(
        self,
        max_requests: int = 30,
        window_seconds: float = 60.0,
    ) -> None:
        self._max_requests = max_requests
        self._window = window_seconds
        # {ip: (tokens_remaining, window_start_ts)}
        self._buckets: Dict[str, Tuple[int, float]] = defaultdict(
            lambda: (max_requests, time.monotonic())
        )

    def _get_client_ip(self, request: Request) -> str:
        """Extract the real client IP, respecting X-Forwarded-For."""
        forwarded_for = request.headers.get("X-Forwarded-For")
        if forwarded_for:
            return forwarded_for.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    async def __call__(self, request: Request) -> None:
        """FastAPI-compatible dependency that enforces the rate limit.

        Raises:
            HTTPException 429: When the caller has exhausted its token budget.
        """
        ip = self._get_client_ip(request)
        now = time.monotonic()
        tokens, window_start = self._buckets[ip]

        # Refill on new window
        if now - window_start >= self._window:
            tokens = self._max_requests
            window_start = now

        if tokens <= 0:
            retry_after = int(self._window - (now - window_start)) + 1
            logger.warning("Rate limit exceeded for client ip_hash=%s", hash(ip))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    f"Rate limit exceeded: {self._max_requests} requests per "
                    f"{int(self._window)} seconds allowed."
                ),
                headers={"Retry-After": str(retry_after)},
            )

        self._buckets[ip] = (tokens - 1, window_start)


# ---------------------------------------------------------------------------
# Singleton rate-limiter instances
# ---------------------------------------------------------------------------

#: Default rate limiter for the /query endpoint (30 req / 60 s)
query_rate_limiter = RateLimiter(max_requests=30, window_seconds=60)
