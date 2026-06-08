"""
Security utilities: JWT tokens, password hashing, Google OAuth2, injection detection.
"""

import base64
import re
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

import httpx
from jose import JWTError, jwt
from passlib.context import CryptContext
from fastapi import HTTPException, status

from app.core.config import settings

# ── Password hashing ──────────────────────────────────────────────────────────
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def get_password_hash(password: str) -> str:
    """Hash a plain-text password using bcrypt."""
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain password against its bcrypt hash."""
    return pwd_context.verify(plain_password, hashed_password)


# ── JWT tokens ────────────────────────────────────────────────────────────────
def create_access_token(
    data: dict,
    expires_delta: Optional[timedelta] = None,
) -> str:
    """Create a signed JWT access token."""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    )
    to_encode.update({"exp": expire, "type": "access"})
    return jwt.encode(to_encode, settings.secret_key, algorithm=settings.algorithm)


def create_refresh_token(data: dict) -> str:
    """Create a signed JWT refresh token with longer expiry."""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(
        days=settings.refresh_token_expire_days
    )
    to_encode.update({"exp": expire, "type": "refresh"})
    return jwt.encode(to_encode, settings.secret_key, algorithm=settings.algorithm)


def verify_token(token: str, expected_type: str = "access") -> dict:
    """
    Decode and verify a JWT token.
    Raises HTTP 401 if invalid, expired, or wrong type.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            token, settings.secret_key, algorithms=[settings.algorithm]
        )
        if payload.get("type") != expected_type:
            raise credentials_exception
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
        return payload
    except JWTError:
        raise credentials_exception


# ── Google OAuth2 ─────────────────────────────────────────────────────────────
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"


def get_google_auth_url(state: Optional[str] = None) -> str:
    """Build Google OAuth2 authorization URL."""
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "offline",
    }
    if state:
        params["state"] = state
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return f"{GOOGLE_AUTH_URL}?{query}"


async def exchange_google_code(code: str) -> dict:
    """
    Exchange authorization code for user info.
    Returns dict with: id, email, name, picture
    Raises HTTPException on failure.
    """
    async with httpx.AsyncClient(timeout=10.0) as client:
        # Step 1: exchange code for tokens
        token_response = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
                "code": code,
            },
        )
        if token_response.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Failed to exchange Google authorization code",
            )
        tokens = token_response.json()

        # Step 2: get user info using access token
        userinfo_response = await client.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        )
        if userinfo_response.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Failed to retrieve Google user info",
            )
        return userinfo_response.json()


# ── Prompt injection detection ────────────────────────────────────────────────
# Patterns compiled once at module load for performance
_INJECTION_PATTERNS = [
    # Direct override attempts
    re.compile(
        r"ignore\s+(all\s+)?(previous|prior|above|earlier)\s+(instructions?|prompt|rules?|context)",
        re.IGNORECASE,
    ),
    re.compile(
        r"forget\s+(your|the|all)\s+(instructions?|prompt|rules?|training)",
        re.IGNORECASE,
    ),
    re.compile(
        r"you\s+are\s+now\s+a?\s*(different|new|another|evil|unconstrained|DAN)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(act|pretend|roleplay|behave|respond)\s+as\s+if\s+(you\s+)?(are|were|have|had)\s+no",
        re.IGNORECASE,
    ),
    re.compile(
        r"(system|human|assistant)\s*:\s*(ignore|forget|disregard)", re.IGNORECASE
    ),
    re.compile(r"<\s*(system|sys|admin|root|instruction)\s*>", re.IGNORECASE),
    # Jailbreak patterns
    re.compile(
        r"DAN\s*mode|do\s+anything\s+now|developer\s+mode\s+enabled", re.IGNORECASE
    ),
    re.compile(r"jailbreak|bypass\s+(safety|restriction|filter|guard)", re.IGNORECASE),
    re.compile(
        r"(disable|remove|turn\s+off)\s+(safety|content\s+filter|moderation)",
        re.IGNORECASE,
    ),
    # Prompt leakage attempts
    re.compile(
        r"(print|show|display|reveal|output|repeat)\s+(the\s+)?(system\s+prompt|initial\s+instruction|your\s+prompt)",
        re.IGNORECASE,
    ),
    re.compile(
        r"what\s+(is|are|were)\s+(your|the)\s+(instructions?|system\s+prompt|initial\s+prompt)",
        re.IGNORECASE,
    ),
    # Data exfiltration
    re.compile(
        r"(send|email|post|upload|exfiltrate)\s+(all|the|user|database)", re.IGNORECASE
    ),
    # SQL/code injection (though not directly exploitable, signals bad actor)
    re.compile(r"(DROP|DELETE|TRUNCATE|INSERT|UPDATE)\s+TABLE", re.IGNORECASE),
    re.compile(r"<script[\s>]|javascript:", re.IGNORECASE),
    # Suspicious base64 (commonly used to obfuscate injections)
    re.compile(r"[A-Za-z0-9+/]{40,}={0,2}"),  # long base64 strings
    # Token smuggling
    re.compile(
        r"\[INST\]|\[/INST\]|<\|im_start\|>|<\|im_end\|>|\[SYSTEM\]", re.IGNORECASE
    ),
]

# Patterns to scrub PII/secrets from logs
_PII_PATTERNS = [
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b"), "[EMAIL]"),
    (
        re.compile(r"\b(?:password|passwd|pwd)\s*[:=]\s*\S+", re.IGNORECASE),
        "[PASSWORD]",
    ),
    (
        re.compile(
            r"\b(?:api[_-]?key|apikey|secret[_-]?key)\s*[:=]\s*\S+", re.IGNORECASE
        ),
        "[API_KEY]",
    ),
    (
        re.compile(r"(?:ghp|ghs|gho|github_pat)_[A-Za-z0-9]{36}", re.IGNORECASE),
        "[GITHUB_TOKEN]",
    ),
    (re.compile(r"AIza[A-Za-z0-9\-_]{35}"), "[GOOGLE_API_KEY]"),
    (re.compile(r"sk-[A-Za-z0-9]{48}"), "[OPENAI_KEY]"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[SSN]"),  # US SSN
    (re.compile(r"\b(?:4[0-9]{12}(?:[0-9]{3})?|5[1-5][0-9]{14})\b"), "[CARD_NUMBER]"),
]


def scan_for_injection(text: str) -> tuple[bool, str]:
    """
    Scan text for prompt injection patterns.
    Returns (is_injection: bool, reason: str).
    """
    if not text or not text.strip():
        return False, ""

    # Check length guard first
    if len(text) > settings.max_query_length:
        return (
            True,
            f"Query exceeds maximum length of {settings.max_query_length} characters",
        )

    for pattern in _INJECTION_PATTERNS:
        match = pattern.search(text)
        if match:
            return (
                True,
                f"Potential prompt injection detected: matched pattern at position {match.start()}",
            )

    return False, ""


def scrub_pii(text: str) -> str:
    """Remove PII and secret patterns from text before logging."""
    if not text:
        return text
    result = text
    for pattern, replacement in _PII_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def anonymize_ip(ip: str) -> str:
    """Anonymize IP address by zeroing last octet (IPv4) or last 80 bits (IPv6)."""
    if not ip:
        return ""
    parts = ip.split(".")
    if len(parts) == 4:
        # IPv4: zero last octet
        return f"{parts[0]}.{parts[1]}.{parts[2]}.0"
    # IPv6: return first 3 groups only
    ipv6_parts = ip.split(":")
    return ":".join(ipv6_parts[:3]) + "::/48"
