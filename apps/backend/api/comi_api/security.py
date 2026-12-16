"""Credential primitives, all from established libraries:

* passwords: argon2id via argon2-cffi;
* random tokens: the stdlib ``secrets`` CSPRNG; only SHA-256 digests of
  bearer-type tokens (session cookies, invite tokens) are stored;
* signed short-lived payloads (OIDC flow cookie, email verification):
  itsdangerous ``URLSafeTimedSerializer`` (HMAC, timestamped).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from functools import lru_cache
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from itsdangerous import BadSignature, URLSafeTimedSerializer

from comi_core.settings import get_settings
from comi_api.errors import ApiError

SESSION_COOKIE = "comi_session"
OIDC_COOKIE = "comi_oidc"
CSRF_HEADER = "x-csrf-token"


@lru_cache
def _hasher(time_cost: int, memory_kib: int) -> PasswordHasher:
    return PasswordHasher(time_cost=time_cost, memory_cost=memory_kib)


def hasher() -> PasswordHasher:
    s = get_settings()
    return _hasher(s.argon2_time_cost, s.argon2_memory_kib)


def hash_password(password: str) -> str:
    return hasher().hash(password)


def verify_password(stored: str | None, password: str) -> tuple[bool, str | None]:
    """Return (ok, new_hash_if_rehash_needed). Always does the expensive work,
    even for accounts without a password, so timing does not reveal them."""
    ph = hasher()
    if stored is None:
        try:
            ph.verify(_dummy_hash(), password)
        except (VerificationError, InvalidHashError):
            pass
        return False, None
    try:
        ph.verify(stored, password)
    except (VerificationError, InvalidHashError):
        return False, None
    return True, (ph.hash(password) if ph.check_needs_rehash(stored) else None)


@lru_cache
def _dummy_hash_for(time_cost: int, memory_kib: int) -> str:
    return _hasher(time_cost, memory_kib).hash(secrets.token_urlsafe(16))


def _dummy_hash() -> str:
    s = get_settings()
    return _dummy_hash_for(s.argon2_time_cost, s.argon2_memory_kib)


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def _serializer(salt: str) -> URLSafeTimedSerializer:
    key = get_settings().secret_key
    if not key:
        raise ApiError(503, "auth_not_configured", "COMI_SECRET_KEY is not set")
    return URLSafeTimedSerializer(key, salt=salt)


def sign(salt: str, payload: dict[str, Any]) -> str:
    return _serializer(salt).dumps(payload)


def unsign(salt: str, value: str, max_age_s: int) -> dict[str, Any] | None:
    """None when the value is tampered with, malformed or expired."""
    try:
        data = _serializer(salt).loads(value, max_age=max_age_s)
    except BadSignature:  # includes SignatureExpired
        return None
    return data if isinstance(data, dict) else None


def normalize_email(email: str) -> str:
    return email.strip().lower()
