"""API-key authentication helpers using constant-time SHA-256 comparison."""

import hashlib
import hmac
from typing import Annotated

from fastapi import Header, HTTPException, status

from app.core.config import Settings, get_settings


def hash_api_key(api_key: str) -> str:
    """Return the hex-encoded SHA-256 digest of an API key."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def verify_api_key(raw_key: str, settings: Settings) -> str | None:
    """Verify an incoming API key against configured keys/hashes in constant time.

    Returns the matched SHA-256 hash (used as ``owner_key_hash``) or ``None``.
    """
    if not raw_key:
        return None

    candidate_hash = hash_api_key(raw_key)
    allowed_hashes = [h.strip().lower() for h in settings.API_KEY_HASHES if h.strip()]
    allowed_hashes.extend(hash_api_key(k) for k in settings.API_KEYS if k)

    matched = False
    for expected_hash in allowed_hashes:
        if hmac.compare_digest(candidate_hash, expected_hash):
            matched = True
    return candidate_hash if matched else None


async def require_api_key(
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> str | None:
    """FastAPI dependency enforcing X-API-Key when AUTH_ENABLED is true.

    Returns the authenticated owner key hash when auth is enabled, or ``None`` when disabled.
    """
    settings = get_settings()
    if not settings.AUTH_ENABLED:
        return None

    if not x_api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-API-Key header",
            headers={"WWW-Authenticate": "ApiKey"},
        )

    owner_hash = verify_api_key(x_api_key, settings)
    if owner_hash is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
            headers={"WWW-Authenticate": "ApiKey"},
        )
    return owner_hash
