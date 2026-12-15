"""Password hashing (Argon2id with a server-side pepper) and JWT access tokens."""

import hashlib
import hmac
import jwt
import secrets
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import HTTPException

from .config import settings
from ..models import UserAccount


password_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)


ACCESS_ALGORITHM = "HS256"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def timestamp() -> str:
    return utc_now().isoformat()


def _jwt_settings() -> tuple[str, str, str, int]:
    secret = settings.jwt_secret
    if len(secret) < 32:
        raise HTTPException(
            status_code=503,
            detail="JWT_SECRET must be configured with at least 32 characters before authentication is enabled.",
        )
    try:
        minutes = int(settings.access_token_minutes)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="ACCESS_TOKEN_MINUTES must be an integer.") from exc
    if not 1 <= minutes <= 60:
        raise HTTPException(status_code=503, detail="ACCESS_TOKEN_MINUTES must be between 1 and 60.")
    return secret, settings.jwt_issuer, settings.jwt_audience, minutes


def validate_jwt_settings() -> None:
    _jwt_settings()


def refresh_token_days() -> int:
    try:
        days = int(settings.refresh_token_days)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="REFRESH_TOKEN_DAYS must be an integer.") from exc
    if not 1 <= days <= 30:
        raise HTTPException(status_code=503, detail="REFRESH_TOKEN_DAYS must be between 1 and 30.")
    return days


def token_hash(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


PASSWORD_HASH_PREFIX = "tutorinn$argon2id$pepper-v1$"


def _password_pepper(*, required: bool = True) -> bytes | None:
    value = settings.password_pepper
    if not value:
        if required:
            raise HTTPException(
                status_code=503,
                detail="PASSWORD_PEPPER must be configured with at least 32 characters before password authentication is enabled.",
            )
        return None
    if len(value) < 32:
        raise HTTPException(
            status_code=503,
            detail="PASSWORD_PEPPER must contain at least 32 characters.",
        )
    return value.encode("utf-8")


def _peppered_password(password: str, pepper: bytes) -> str:
    # HMAC keeps the deployment-only pepper out of the database and lets Argon2
    # continue to provide a unique random salt for every stored password.
    return hmac.new(pepper, password.encode("utf-8"), hashlib.sha256).hexdigest()


def hash_password(password: str) -> str:
    pepper = _password_pepper()
    assert pepper is not None
    return PASSWORD_HASH_PREFIX + password_hasher.hash(_peppered_password(password, pepper))


def verify_password(password: str, password_hash: str) -> bool:
    try:
        if password_hash.startswith(PASSWORD_HASH_PREFIX):
            pepper = _password_pepper()
            assert pepper is not None
            encoded_hash = password_hash[len(PASSWORD_HASH_PREFIX):]
            return password_hasher.verify(encoded_hash, _peppered_password(password, pepper))
        # Backward-compatible verification for accounts created before the
        # server-side pepper was introduced. Successful logins are upgraded
        # by the login route before a session is issued.
        return password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_hash_needs_upgrade(password_hash: str) -> bool:
    if not password_hash.startswith(PASSWORD_HASH_PREFIX):
        return True
    encoded_hash = password_hash[len(PASSWORD_HASH_PREFIX):]
    try:
        return password_hasher.check_needs_rehash(encoded_hash)
    except (VerificationError, InvalidHashError):
        return True


def create_access_token(account: UserAccount, session_id: int) -> tuple[str, int]:
    secret, issuer, audience, minutes = _jwt_settings()
    now = utc_now()
    payload = {
        "sub": str(account.id),
        "role": account.role,
        "sid": str(session_id),
        "iss": issuer,
        "aud": audience,
        "iat": now,
        "exp": now + timedelta(minutes=minutes),
        "jti": secrets.token_urlsafe(16),
    }
    return jwt.encode(payload, secret, algorithm=ACCESS_ALGORITHM), minutes * 60


def decode_access_token(token: str) -> dict:
    secret, issuer, audience, _ = _jwt_settings()
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[ACCESS_ALGORITHM],
            issuer=issuer,
            audience=audience,
            options={"require": ["sub", "role", "sid", "iss", "aud", "iat", "exp", "jti"]},
        )
        if not str(claims.get("sub", "")).isdigit() or not str(claims.get("sid", "")).isdigit():
            raise jwt.InvalidTokenError("Invalid account or session subject.")
        return claims
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired access token.") from exc
