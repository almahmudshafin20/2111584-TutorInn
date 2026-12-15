"""Security and activity event recording, and rate limits built on those events."""

import re
from datetime import timedelta

from fastapi import HTTPException, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .config import settings
from .security import timestamp, utc_now
from ..models import SecurityEvent


def _safe_log_text(value: str, limit: int) -> str:
    cleaned = "".join(character for character in str(value or "") if character.isprintable())
    # Redact bearer credentials and JWT-shaped values even when callers omit
    # a key name (for example, a copied Authorization header).
    cleaned = re.sub(r"(?i)\bBearer\s+[^\s,;]+", "Bearer [REDACTED]", cleaned)
    cleaned = re.sub(
        r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b",
        "[REDACTED_JWT]",
        cleaned,
    )
    cleaned = re.sub(
        r"""(?i)(password(?:[_ -]?hash)?|(?:access[_ -]?|refresh[_ -]?)?token(?:[_ -]?hash)?|authorization|cookie|secret|csrf|api[_ -]?key|credential|hash)[\"']?\s*[:=]\s*(?:"[^"]*"|'[^']*'|[^\s,;}]+)""",
        r"\1=[REDACTED]",
        cleaned,
    )
    return cleaned[:limit]


def record_security_event(
    db: Session,
    event_type: str,
    request: Request,
    *,
    account_id: int | None = None,
    attempted_email: str = "",
    details: str = "",
) -> None:
    ip_address = (request.client.host if request.client else "")[:64]
    # Apply write caps only to untrusted/high-volume signals. Never drop
    # authenticated audit events, successful security transitions or moderation history.
    noisy_event = (
        event_type in {"login_failed", "access_token_rejected", "refresh_token_rejected", "auth_rate_limited"}
        or event_type.startswith("auth_attempt_")
    )
    if noisy_event:
        try:
            write_limit = int(settings.security_event_max_per_minute)
        except ValueError:
            write_limit = 60
        if not 1 <= write_limit <= 1000:
            write_limit = 60
        cutoff = (utc_now() - timedelta(minutes=1)).isoformat()
        recent_writes = int(db.scalar(
            select(func.count()).select_from(SecurityEvent).where(
                SecurityEvent.ip_address == ip_address,
                SecurityEvent.created_at >= cutoff,
                or_(
                SecurityEvent.event_type.in_([
                    "login_failed", "access_token_rejected", "refresh_token_rejected",
                    "auth_rate_limited",
                ]),
                SecurityEvent.event_type.like("auth_attempt_%"),
            ),
            )
        ) or 0)
        if recent_writes >= write_limit:
            return
    safe_email = _safe_log_text(attempted_email.strip().lower(), 255)
    db.add(SecurityEvent(
        account_id=account_id,
        event_type=_safe_log_text(event_type, 64),
        attempted_email=safe_email,
        ip_address=ip_address,
        user_agent=_safe_log_text(request.headers.get("user-agent", ""), 512),
        details=_safe_log_text(details, 2000),
        created_at=timestamp(),
    ))
    db.commit()


def record_activity_event(
    db: Session,
    request: Request,
    *,
    actor_account_id: int | None,
    actor_role: str,
    action: str,
    target_type: str,
    target_id: int | str,
    details: str = "",
) -> None:
    """Record a successful, attributable product action without storing submitted content or secrets."""
    safe_action = re.sub(r"[^a-z0-9_]", "_", action.lower())[:48]
    context = (
        f"actor_role={actor_role}; target_type={target_type}; target_id={target_id}"
        + (f"; {details}" if details else "")
    )
    record_security_event(
        db, f"activity_{safe_action}", request, account_id=actor_account_id,
        attempted_email=f"{target_type}:{target_id}", details=context,
    )


def enforce_auth_rate_limit(
    db: Session,
    request: Request,
    bucket: str,
    *,
    limit_env: str,
    window_env: str,
    default_limit: int,
    default_window_seconds: int,
    attempted_email: str = "",
) -> None:
    try:
        limit = int(settings.get(limit_env, str(default_limit)))
        window_seconds = int(settings.get(window_env, str(default_window_seconds)))
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="Authentication rate-limit settings must be integers.") from exc
    if not 1 <= limit <= 10000 or not 1 <= window_seconds <= 86400:
        raise HTTPException(status_code=503, detail="Authentication rate-limit settings are outside their allowed ranges.")
    ip_address = (request.client.host if request.client else "")[:64]
    event_type = f"auth_attempt_{bucket}"
    cutoff = (utc_now() - timedelta(seconds=window_seconds)).isoformat()
    attempts = int(db.scalar(
        select(func.count()).select_from(SecurityEvent).where(
            SecurityEvent.event_type == event_type,
            SecurityEvent.ip_address == ip_address,
            SecurityEvent.created_at >= cutoff,
        )
    ) or 0)
    if attempts >= limit:
        record_security_event(db, "auth_rate_limited", request, attempted_email=attempted_email, details=f"bucket={bucket}; window_seconds={window_seconds}")
        raise HTTPException(status_code=429, detail="Too many authentication requests. Please wait and try again.")
    record_security_event(db, event_type, request, attempted_email=attempted_email, details=f"bucket={bucket}")


def failed_login_count(db: Session, email: str, lockout_minutes: int) -> int:
    cutoff = (utc_now() - timedelta(minutes=lockout_minutes)).isoformat()
    return int(db.scalar(
        select(func.count()).select_from(SecurityEvent).where(
            SecurityEvent.event_type == "login_failed",
            SecurityEvent.attempted_email == email.strip().lower(),
            SecurityEvent.created_at >= cutoff,
        )
    ) or 0)
