"""Authentication dependency, role checks and the Admin permission matrix."""

from typing import Callable

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .audit import record_security_event
from .security import decode_access_token, timestamp
from ..database import get_db
from ..models import RefreshSession, UserAccount


bearer_scheme = HTTPBearer(auto_error=False)


def get_current_account(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> UserAccount:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})
    try:
        claims = decode_access_token(credentials.credentials)
    except HTTPException:
        record_security_event(db, "access_token_rejected", request, details=f"path={request.url.path}; reason=invalid_or_expired")
        raise
    account = db.get(UserAccount, int(claims["sub"]))
    if account is None:
        raise HTTPException(status_code=401, detail="Account no longer exists.", headers={"WWW-Authenticate": "Bearer"})
    session = db.get(RefreshSession, int(claims["sid"]))
    if (
        session is None
        or session.account_id != account.id
        or session.revoked_at is not None
        or session.expires_at <= timestamp()
    ):
        raise HTTPException(status_code=401, detail="Your session is no longer active. Sign in again.")
    if account.status != "active":
        record_security_event(db, "blocked_inactive_account", request, account_id=account.id)
        raise HTTPException(status_code=403, detail="This account is suspended or inactive.")
    # The role claim is informational. Current database role/status is authoritative.
    return account


def require_roles(*roles: str) -> Callable:
    def role_dependency(
        request: Request,
        account: UserAccount = Depends(get_current_account),
        db: Session = Depends(get_db),
    ) -> UserAccount:
        if account.role not in roles:
            record_security_event(
                db, "access_denied", request, account_id=account.id,
                details=f"Required role: {', '.join(roles)}; current role: {account.role}",
            )
            raise HTTPException(status_code=403, detail="You do not have permission to perform this action.")
        return account
    return role_dependency


ADMIN_PERMISSION_MATRIX: dict[str, frozenset[str]] = {
    "view_dashboard": frozenset({"admin"}),
    "view_users": frozenset({"admin"}),
    "manage_accounts": frozenset({"admin"}),
    "manage_admin_roles": frozenset({"admin"}),
    "view_tutors": frozenset({"admin"}),
    "manage_tutor_verification": frozenset({"admin"}),
    "view_requests": frozenset({"admin", "moderator"}),
    "view_activity": frozenset({"admin"}),
    "view_security": frozenset({"admin"}),
    "view_tasks": frozenset({"admin", "moderator"}),
    "delete_tasks": frozenset({"admin", "moderator"}),
    "view_groups": frozenset({"admin", "moderator"}),
    "delete_groups": frozenset({"admin", "moderator"}),
    "export_data": frozenset({"admin"}),
    "manage_retention": frozenset({"admin"}),
    "moderate_learning": frozenset({"admin", "moderator"}),
}


def require_admin_permission(permission: str):
    if permission not in ADMIN_PERMISSION_MATRIX:
        raise RuntimeError(f"Unknown Admin permission: {permission}")

    def dependency(account: UserAccount = Depends(require_roles("admin", "moderator"))) -> UserAccount:
        if account.role not in ADMIN_PERMISSION_MATRIX[permission]:
            raise HTTPException(status_code=403, detail=f"Admin permission required: {permission}.")
        return account

    return dependency
