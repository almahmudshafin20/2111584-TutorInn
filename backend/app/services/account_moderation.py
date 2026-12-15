"""Account status changes (active, banned, suspended) shared by the Admin moderation routes."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.security import timestamp
from ..models import RefreshSession, UserAccount

ACCOUNT_STATUSES = {"active", "banned", "suspended"}


def clean_reason(reason: object, message: str = "Provide a moderation reason between 5 and 500 characters.") -> str:
    """Return the trimmed reason or raise 422 when it is shorter than 5 or longer than 500 characters."""
    value = str(reason or "").strip()
    if len(value) < 5 or len(value) > 500:
        raise HTTPException(status_code=422, detail=message)
    return value


def revoke_sessions(db: Session, account_id: int) -> None:
    """Revoke every open refresh session so a banned or suspended account is signed out everywhere."""
    now = timestamp()
    for session in db.scalars(select(RefreshSession).where(
        RefreshSession.account_id == account_id, RefreshSession.revoked_at.is_(None)
    )).all():
        session.revoked_at = now


def moderatable_account(db: Session, actor: UserAccount, account_id: int) -> UserAccount:
    """Load an account an Admin may moderate, or raise the matching HTTP error."""
    target = db.get(UserAccount, account_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    if target.status == "deletion_pending":
        raise HTTPException(status_code=409, detail="Review the pending account deletion request instead of changing this account status directly.")
    if target.is_first_admin:
        raise HTTPException(status_code=403, detail="The designated First Admin account is protected from suspension or moderation.")
    if target.id == actor.id or target.role == "admin":
        raise HTTPException(status_code=409, detail="Admin accounts and your own account cannot be moderated here.")
    return target


def apply_status(db: Session, target: UserAccount, status_value: str) -> str:
    """Set the new status, sign the account out when it is no longer active, and return the previous status.

    The caller commits and writes the audit record.
    """
    if status_value not in ACCOUNT_STATUSES:
        raise HTTPException(status_code=422, detail="Status must be active, banned or suspended.")
    previous = target.status
    target.status = status_value
    target.updated_at = timestamp()
    if status_value != "active":
        revoke_sessions(db, target.id)
    return previous
