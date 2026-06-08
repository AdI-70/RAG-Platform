"""
RAG Platform — Authentication Router  (v1)
==========================================
Endpoints:
  POST   /auth/login              – Email + password login
  POST   /auth/refresh            – Exchange refresh token for new access token
  POST   /auth/logout             – Invalidate refresh token (Redis block-list)
  GET    /auth/google/login       – Redirect to Google OAuth2
  GET    /auth/google/callback    – Handle Google OAuth2 callback
  GET    /auth/me                 – Return current user profile
  POST   /auth/change-password    – Change password for password-based accounts
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_active_user, get_db
from app.core.config import settings
from app.core.logging import get_logger
from app.core.security import (
    create_access_token,
    create_refresh_token,
    exchange_google_code,
    get_google_auth_url,
    get_password_hash,
    verify_password,
    verify_token,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

# ---------------------------------------------------------------------------
# Redis client (for refresh-token block-list)
# ---------------------------------------------------------------------------


def _get_redis() -> aioredis.Redis:  # type: ignore[type-arg]
    """Return a lazy Redis client.  Connection is established on first use."""
    return aioredis.from_url(
        settings.redis_url,
        encoding="utf-8",
        decode_responses=True,
    )


_REDIS_BLOCKLIST_PREFIX = "rag:token:blocklist:"
_REFRESH_TOKEN_TTL = settings.refresh_token_expire_days * 86_400  # seconds


async def _is_token_blocked(jti: str) -> bool:
    """Check whether a token JTI exists in the Redis block-list."""
    redis = _get_redis()
    try:
        result = await redis.exists(f"{_REDIS_BLOCKLIST_PREFIX}{jti}")
        return bool(result)
    except Exception as exc:
        logger.error("Redis block-list check failed: %s", exc)
        # Fail open (allow the token) to avoid a Redis outage locking out users.
        # In a high-security environment flip this to fail closed.
        return False
    finally:
        await redis.aclose()


async def _block_token(jti: str) -> None:
    """Add a token JTI to the Redis block-list with TTL."""
    redis = _get_redis()
    try:
        await redis.setex(
            f"{_REDIS_BLOCKLIST_PREFIX}{jti}",
            _REFRESH_TOKEN_TTL,
            "1",
        )
    except Exception as exc:
        logger.error("Failed to write token to Redis block-list: %s", exc)
    finally:
        await redis.aclose()


# ---------------------------------------------------------------------------
# Pydantic schemas (request / response)
# ---------------------------------------------------------------------------


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class AccessTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., description="Valid JWT refresh token")


class LogoutRequest(BaseModel):
    refresh_token: str = Field(..., description="Refresh token to invalidate")


class UserProfileResponse(BaseModel):
    id: UUID
    email: str
    full_name: Optional[str] = None
    role: str
    tenant_id: Optional[UUID] = None
    is_active: bool
    auth_provider: str
    created_at: datetime

    class Config:
        from_attributes = True


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8, max_length=128)


# ---------------------------------------------------------------------------
# Helper: create token pair for a user
# ---------------------------------------------------------------------------


def _make_token_pair(user_id: str, role: str, tenant_id: Optional[str]) -> TokenResponse:
    """Generate a fresh access + refresh token pair for the given user."""
    token_data = {
        "sub": user_id,
        "role": role,
        "tenant_id": tenant_id,
    }
    return TokenResponse(
        access_token=create_access_token(token_data),
        refresh_token=create_refresh_token({"sub": user_id}),
    )


# ---------------------------------------------------------------------------
# POST /auth/login
# ---------------------------------------------------------------------------


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Email + password login",
    status_code=status.HTTP_200_OK,
)
async def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Authenticate with email and password.

    Returns a JWT access token and a refresh token on success.
    Always returns 401 (not 404) when credentials are wrong, to prevent
    user-enumeration attacks.
    """
    from app.db.models import User  # type: ignore[import]  # lazy import

    result = await db.execute(
        select(User).where(User.email == form_data.username.lower().strip())
    )
    user = result.scalar_one_or_none()

    # Constant-time-ish check (always call verify_password to avoid timing attacks)
    dummy_hash = "$2b$12$aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    password_ok = verify_password(
        form_data.password,
        user.hashed_password if user else dummy_hash,
    )

    if not user or not password_ok:
        logger.warning("Failed login attempt for email_hash=%s",
                       hashlib.sha256(form_data.username.encode()).hexdigest()[:12])
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled. Please contact support.",
        )

    if user.auth_provider != "local":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"This account uses '{user.auth_provider}' sign-in. "
                   "Please use the appropriate login method.",
        )

    logger.info("Successful login for user_id=%s", user.id)
    return _make_token_pair(
        str(user.id),
        user.role,
        str(user.tenant_id) if user.tenant_id else None,
    )


# ---------------------------------------------------------------------------
# POST /auth/refresh
# ---------------------------------------------------------------------------


@router.post(
    "/refresh",
    response_model=AccessTokenResponse,
    summary="Refresh access token",
    status_code=status.HTTP_200_OK,
)
async def refresh_access_token(
    body: RefreshRequest,
    db: AsyncSession = Depends(get_db),
) -> AccessTokenResponse:
    """Exchange a valid refresh token for a new access token.

    The refresh token's JTI is checked against the Redis block-list so
    previously logged-out tokens cannot be reused.
    """
    from app.db.models import User  # type: ignore[import]

    payload = verify_token(body.refresh_token, expected_type="refresh")
    user_id: str = payload["sub"]
    jti: str = payload.get("jti", "")

    if await _is_token_blocked(jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has been revoked.",
        )

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or account is inactive.",
        )

    new_access = create_access_token(
        {
            "sub": str(user.id),
            "role": user.role,
            "tenant_id": str(user.tenant_id) if user.tenant_id else None,
        }
    )
    logger.info("Access token refreshed for user_id=%s", user.id)
    return AccessTokenResponse(access_token=new_access)


# ---------------------------------------------------------------------------
# POST /auth/logout
# ---------------------------------------------------------------------------


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Logout — invalidate refresh token",
)
async def logout(body: LogoutRequest) -> Response:
    """Invalidate the supplied refresh token by adding its JTI to Redis.

    The client should also discard the access token locally.
    Returns 204 No Content on success.
    """
    try:
        payload = verify_token(body.refresh_token, expected_type="refresh")
        jti: str = payload.get("jti", "")
        if jti:
            await _block_token(jti)
            logger.info("Refresh token revoked jti_prefix=%s", jti[:8])
    except HTTPException:
        # Accept invalid/expired tokens gracefully — logout should always succeed
        pass
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# GET /auth/google/login
# ---------------------------------------------------------------------------


@router.get(
    "/google/login",
    summary="Initiate Google OAuth2 flow",
    status_code=status.HTTP_307_TEMPORARY_REDIRECT,
)
async def google_login() -> RedirectResponse:
    """Redirect the browser to Google's OAuth2 consent screen."""
    url = get_google_auth_url()
    return RedirectResponse(url=url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)


# ---------------------------------------------------------------------------
# GET /auth/google/callback
# ---------------------------------------------------------------------------


@router.get(
    "/google/callback",
    response_model=TokenResponse,
    summary="Google OAuth2 callback",
    status_code=status.HTTP_200_OK,
)
async def google_callback(
    code: str,
    state: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Handle the OAuth2 callback from Google.

    - Exchanges the authorisation code for a Google user profile.
    - Creates a new local ``User`` record if the email is new, or updates
      the existing one.
    - Returns a JWT token pair.
    """
    from app.db.models import User  # type: ignore[import]

    google_user = await exchange_google_code(code)

    email: str = google_user.get("email", "").lower().strip()
    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google did not return an email address.",
        )

    if not google_user.get("verified_email", False):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google account email is not verified.",
        )

    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()

    if user is None:
        # Create a new OAuth user — no password set
        user = User(
            email=email,
            full_name=google_user.get("name"),
            hashed_password="",  # empty — OAuth users cannot use password login
            auth_provider="google",
            google_id=google_user.get("id"),
            is_active=True,
            role="user",
        )
        db.add(user)
        await db.flush()  # assign PK
        logger.info(
            "New user created via Google OAuth: email_hash=%s",
            hashlib.sha256(email.encode()).hexdigest()[:12],
        )
    else:
        # Update profile fields that may have changed
        user.full_name = user.full_name or google_user.get("name")
        user.google_id = google_user.get("id")
        if user.auth_provider != "google":
            logger.warning(
                "Email collision: existing %s user logging in via Google "
                "email_hash=%s",
                user.auth_provider,
                hashlib.sha256(email.encode()).hexdigest()[:12],
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "An account with this email already exists and uses a "
                    f"different login method ('{user.auth_provider}'). "
                    "Please sign in with your original method."
                ),
            )

    await db.commit()
    await db.refresh(user)

    return _make_token_pair(
        str(user.id),
        user.role,
        str(user.tenant_id) if user.tenant_id else None,
    )


# ---------------------------------------------------------------------------
# GET /auth/me
# ---------------------------------------------------------------------------


@router.get(
    "/me",
    response_model=UserProfileResponse,
    summary="Get current user profile",
    status_code=status.HTTP_200_OK,
)
async def get_me(
    current_user=Depends(get_current_active_user),
) -> UserProfileResponse:
    """Return the authenticated user's profile."""
    return UserProfileResponse.model_validate(current_user)


# ---------------------------------------------------------------------------
# POST /auth/change-password
# ---------------------------------------------------------------------------


@router.post(
    "/change-password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change password",
)
async def change_password(
    body: ChangePasswordRequest,
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Change the password for a password-based (local) account.

    OAuth-based users (Google, etc.) cannot use this endpoint.

    Rules enforced:
      - Current password must be correct.
      - New password must be ≥ 8 characters (enforced by Pydantic schema).
      - New password must differ from the current one.
    """
    if current_user.auth_provider != "local":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Your account uses '{current_user.auth_provider}' sign-in "
                "and does not have a local password to change."
            ),
        )

    if not verify_password(body.current_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    if body.current_password == body.new_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be different from the current password.",
        )

    current_user.hashed_password = get_password_hash(body.new_password)
    current_user.updated_at = datetime.now(timezone.utc)
    db.add(current_user)
    await db.commit()

    logger.info("Password changed for user_id=%s", current_user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
