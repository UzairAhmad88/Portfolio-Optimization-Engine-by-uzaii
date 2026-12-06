"""
Cryptographic security utilities for password hashing, JWT creation/validation, and login rate limiting.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import bcrypt
import jwt

logger = logging.getLogger("app.auth.security")

# Canonical development secret key reserved strictly for non-production environments
DEV_JWT_SECRET_KEY = "quant_engine_dev_secret_key_change_in_production_9f83a2b1c0d4e5"
JWT_ALGORITHM = "HS256"
DEFAULT_TOKEN_EXPIRE_MINUTES = int(os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))
TOKEN_ISSUER = "quant-portfolio-engine"

# Explicit blacklist of known development keys and example placeholders
KNOWN_INSECURE_SECRETS: frozenset[str] = frozenset([
    "quant_engine_dev_secret_key_change_in_production_9f83a2b1c0d4e5",
    "change_me_to_a_secure_random_hex_key_before_production_deployment",
    "change_this_to_a_cryptographically_secure_random_key_in_production",
    "change-this-to-a-secure-random-secret-in-production",
    "secret",
    "password",
    "jwt_secret",
    "changeme",
    "dev_secret",
])


def is_production_environment() -> bool:
    """
    Returns True if the application environment is configured for production.
    Checks APP_ENV and ENVIRONMENT case-insensitively.
    """
    app_env = os.environ.get("APP_ENV", os.environ.get("ENVIRONMENT", "")).strip().lower()
    return app_env in ("production", "prod")


def get_jwt_secret_key() -> str:
    """
    Resolves and cryptographically validates the JWT signing secret key.

    Security Rules:
    - Production Mode (APP_ENV=production|prod):
      1. Secret must be explicitly provided in JWT_SECRET_KEY.
      2. Secret must NOT match any known development or placeholder key.
      3. Secret must satisfy a minimum length of 32 characters (256 bits).
      Violations fail closed immediately with a non-sensitive RuntimeError.
    - Non-Production Mode (development, test, local, or unset):
      Uses JWT_SECRET_KEY if explicitly set, or safely falls back to DEV_JWT_SECRET_KEY.
    """
    secret = os.environ.get("JWT_SECRET_KEY", "").strip()
    is_prod = is_production_environment()

    if is_prod:
        if not secret:
            raise RuntimeError(
                "Production configuration error: JWT_SECRET_KEY environment variable is mandatory when APP_ENV=production."
            )
        if secret in KNOWN_INSECURE_SECRETS:
            raise RuntimeError(
                "Production configuration error: JWT_SECRET_KEY cannot use a known default or placeholder secret in production."
            )
        if len(secret) < 32:
            raise RuntimeError(
                "Production configuration error: JWT_SECRET_KEY must be at least 32 characters (256 bits) in production."
            )
        return secret

    if secret:
        return secret
    return DEV_JWT_SECRET_KEY


def validate_jwt_configuration() -> None:
    """
    Validates JWT signing configuration at application startup.
    Fails closed if running in production with an invalid secret key.
    """
    get_jwt_secret_key()


def validate_production_configuration() -> None:
    """
    Validates complete production security configuration at application startup:
    1. Cryptographically validates JWT signing secret key.
    2. Validates PostgreSQL connection string and database password.
    Fails closed immediately if running in production with invalid or placeholder secrets.
    """
    from app.db.session import validate_database_configuration
    validate_jwt_configuration()
    validate_database_configuration()


# Retained for backward compatibility with existing imports
JWT_SECRET_KEY = DEV_JWT_SECRET_KEY


def hash_password(password: str) -> str:
    """
    Computes a cryptographic bcrypt hash of the plain password using a random salt.
    """
    pw_bytes = password.encode("utf-8")
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(pw_bytes, salt)
    return hashed.decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Verifies a plaintext password against a stored bcrypt hash in constant time.
    """
    try:
        pw_bytes = plain_password.encode("utf-8")
        hash_bytes = hashed_password.encode("utf-8")
        return bcrypt.checkpw(pw_bytes, hash_bytes)
    except Exception as exc:
        logger.warning("Password verification encountered an error: %s", exc)
        return False


def create_access_token(
    subject: str,
    claims: dict[str, Any] | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    """
    Creates a signed JWT access token containing subject (user_id), claims, and expiration.
    """
    now = datetime.now(timezone.utc)
    if expires_delta is not None:
        expire = now + expires_delta
    else:
        expire = now + timedelta(minutes=DEFAULT_TOKEN_EXPIRE_MINUTES)

    payload: dict[str, Any] = {
        "sub": subject,
        "iss": TOKEN_ISSUER,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "jti": str(uuid4()),
    }
    if claims:
        payload.update(claims)

    secret_key = get_jwt_secret_key()
    encoded_jwt = jwt.encode(payload, secret_key, algorithm=JWT_ALGORITHM)
    return encoded_jwt


def decode_access_token(token: str) -> dict[str, Any]:
    """
    Decodes and validates a JWT token signature and expiration.
    Raises jwt.ExpiredSignatureError or jwt.InvalidTokenError on failure.
    """
    secret_key = get_jwt_secret_key()
    return jwt.decode(
        token,
        secret_key,
        algorithms=[JWT_ALGORITHM],
        issuer=TOKEN_ISSUER,
        options={"require": ["exp", "sub", "iat"]},
    )


class LoginRateLimiter:
    """
    In-memory, thread-safe rate limiter to mitigate brute-force authentication attempts.
    Locks out an IP or email identifier after MAX_FAILURES consecutive failed attempts.
    """

    MAX_FAILURES = 5
    LOCKOUT_SECONDS = 300  # 5 minutes

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # Maps identifier -> list of failure timestamps
        self._failures: dict[str, list[float]] = {}

    def is_locked_out(self, identifier: str) -> bool:
        norm_id = identifier.strip().lower()
        now = time.monotonic()
        with self._lock:
            timestamps = self._failures.get(norm_id, [])
            # Purge timestamps outside the lockout window
            valid_timestamps = [t for t in timestamps if now - t < self.LOCKOUT_SECONDS]
            self._failures[norm_id] = valid_timestamps
            return len(valid_timestamps) >= self.MAX_FAILURES

    def record_failure(self, identifier: str) -> int:
        norm_id = identifier.strip().lower()
        now = time.monotonic()
        with self._lock:
            timestamps = self._failures.setdefault(norm_id, [])
            timestamps.append(now)
            # Retain only recent timestamps
            self._failures[norm_id] = [t for t in timestamps if now - t < self.LOCKOUT_SECONDS]
            return len(self._failures[norm_id])

    def reset(self, identifier: str) -> None:
        norm_id = identifier.strip().lower()
        with self._lock:
            self._failures.pop(norm_id, None)

    def clear_all(self) -> None:
        with self._lock:
            self._failures.clear()


rate_limiter = LoginRateLimiter()
