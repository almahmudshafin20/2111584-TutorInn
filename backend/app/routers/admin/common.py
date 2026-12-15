"""Dependencies and helpers shared by the Admin routers."""

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ...core.audit import record_security_event
from ...core.rbac import require_roles
from ...models import UserAccount


def _admin(account: UserAccount = Depends(require_roles("admin"))) -> UserAccount:
    return account


def _audit(db: Session, request: Request, actor: UserAccount, action: str, target: str, reason: str = "") -> None:
    record_security_event(
        db, "admin_" + action, request, account_id=actor.id,
        attempted_email=target[:255],
        details=(f"actor_role={actor.role}; target={target}; reason={reason.strip()}" if reason else f"actor_role={actor.role}; target={target}")[:2000],
    )


def _moderation_reason(payload: dict, action: str) -> str:
    reason = str(payload.get("reason", "")).strip()
    if payload.get("confirm") is not True:
        raise HTTPException(status_code=422, detail=f"Explicit confirmation is required before {action}.")
    if len(reason) < 5 or len(reason) > 500:
        raise HTTPException(status_code=422, detail="Provide a moderation reason between 5 and 500 characters.")
    return reason
