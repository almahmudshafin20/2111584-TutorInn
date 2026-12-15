"""Admin account moderation: ban, unban, suspend and bulk status changes.

Every change needs a reason, signs a banned or suspended account out everywhere, and is
written to the audit log with the acting Admin, the time, the previous status and the reason.
"""

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ...core.rbac import require_admin_permission
from ...database import get_db
from ...models import UserAccount
from ...schemas import AdminModerationReasonInput
from ...services.account_moderation import apply_status, clean_reason, moderatable_account
from ...services.admin_queries import account_payload
from .common import _audit

router = APIRouter(tags=["Admin"])

_COMMON_ERRORS = (
    "Errors: 403 for the protected First Admin account, 404 for an unknown account, "
    "409 for Admin accounts, your own account or an account with a pending deletion request, "
    "422 for a reason shorter than 5 or longer than 500 characters."
)


@router.post(
    "/api/admin/users/{account_id}/ban",
    summary="Ban an account",
    description=(
        "Sets a Student or Tutor account to `banned`. The account is signed out of every session at once "
        "and cannot sign in until it is unbanned. The acting Admin, the time, the previous status and the "
        "reason are written to the audit log (event `admin_account_banned`). "
        "Returns 409 when the account is already banned. " + _COMMON_ERRORS
    ),
)
def ban_account(account_id: int, payload: AdminModerationReasonInput, request: Request,
                db: Session = Depends(get_db),
                actor: UserAccount = Depends(require_admin_permission("manage_accounts"))) -> dict:
    reason = clean_reason(payload.reason)
    target = moderatable_account(db, actor, account_id)
    if target.status == "banned":
        raise HTTPException(status_code=409, detail="This account is already banned.")
    previous = apply_status(db, target, "banned")
    db.commit()
    _audit(db, request, actor, "account_banned", f"{target.id}:{target.email}", f"{previous} -> banned; {reason}")
    return account_payload(target, db)


@router.post(
    "/api/admin/users/{account_id}/unban",
    summary="Unban an account",
    description=(
        "Restores a `banned` or `suspended` Student or Tutor account to `active` so it can sign in again. "
        "The acting Admin, the time, the previous status and the reason are written to the audit log "
        "(event `admin_account_unbanned`). Returns 409 when the account is not banned or suspended. "
        + _COMMON_ERRORS
    ),
)
def unban_account(account_id: int, payload: AdminModerationReasonInput, request: Request,
                  db: Session = Depends(get_db),
                  actor: UserAccount = Depends(require_admin_permission("manage_accounts"))) -> dict:
    reason = clean_reason(payload.reason)
    target = moderatable_account(db, actor, account_id)
    if target.status not in {"banned", "suspended"}:
        raise HTTPException(status_code=409, detail="This account is not banned or suspended.")
    previous = apply_status(db, target, "active")
    db.commit()
    _audit(db, request, actor, "account_unbanned", f"{target.id}:{target.email}", f"{previous} -> active; {reason}")
    return account_payload(target, db)


@router.patch(
    "/api/admin/users/{account_id}/status",
    summary="Set account status (active, banned or suspended)",
    description=(
        "General status change used by the Admin dashboard. `status: banned` bans, `status: active` unbans "
        "and `status: suspended` suspends. The dedicated ban and unban endpoints do the same with clearer "
        "names. The change is written to the audit log (event `admin_account_status_changed`). " + _COMMON_ERRORS
    ),
)
def update_user_status(account_id: int, request: Request,
                       payload: dict = Body(
                           ...,
                           description="`status`: active, banned or suspended. `reason`: 5-500 characters.",
                           examples=[{"status": "banned", "reason": "Repeated spam in learning posts"}],
                       ),
                       db: Session = Depends(get_db),
                       actor: UserAccount = Depends(require_admin_permission("manage_accounts"))) -> dict:
    status_value = payload.get("status")
    if status_value not in {"active", "banned", "suspended"}:
        raise HTTPException(status_code=422, detail="Status must be active, banned or suspended.")
    reason = clean_reason(payload.get("reason"))
    target = moderatable_account(db, actor, account_id)
    previous = apply_status(db, target, status_value)
    db.commit()
    _audit(db, request, actor, "account_status_changed", f"{target.id}:{target.email}",
           f"{previous} -> {status_value}; {reason}")
    return account_payload(target, db)


@router.post(
    "/api/admin/users/bulk-status",
    summary="Set the status of up to 50 accounts",
    description=(
        "Applies one status and reason to between 1 and 50 unique accounts. Each account is checked on its "
        "own; Admin accounts, your own account and accounts with a pending deletion request are skipped and "
        "reported in `results`. Every successful change is written to the audit log."
    ),
)
def bulk_user_status(request: Request,
                     payload: dict = Body(
                         ...,
                         description="`account_ids`: 1-50 unique integer IDs. `status`: active, banned or suspended. `reason`: 5-500 characters.",
                         examples=[{"account_ids": [12, 15], "status": "suspended", "reason": "Spam wave under review"}],
                     ),
                     db: Session = Depends(get_db),
                     actor: UserAccount = Depends(require_admin_permission("manage_accounts"))) -> dict:
    ids = payload.get("account_ids")
    status_value = payload.get("status")
    if not isinstance(ids, list) or not ids or len(ids) > 50 or any(type(i) is not int for i in ids) or len(ids) != len(set(ids)):
        raise HTTPException(status_code=422, detail="Select between 1 and 50 unique account IDs.")
    reason = str(payload.get("reason", "")).strip()
    if status_value not in {"active", "banned", "suspended"} or len(reason) < 5 or len(reason) > 500:
        raise HTTPException(status_code=422, detail="Choose a valid status and provide a moderation reason.")
    results = []
    for account_id in ids:
        target = db.get(UserAccount, account_id)
        if target is None:
            results.append({"account_id": account_id, "success": False, "error": "Account not found."})
            continue
        if target.status == "deletion_pending":
            results.append({"account_id": account_id, "success": False, "error": "Review the pending account deletion request instead."})
            continue
        if target.id == actor.id or target.role == "admin":
            results.append({"account_id": account_id, "success": False, "error": "Admin accounts cannot be bulk moderated."})
            continue
        apply_status(db, target, status_value)
        results.append({"account_id": account_id, "success": True})
    db.commit()
    for result in results:
        if result["success"]:
            _audit(db, request, actor, "bulk_account_status_changed", str(result["account_id"]),
                   f"{status_value}; {reason}")
    return {"results": results, "succeeded": sum(item["success"] for item in results),
            "failed": sum(not item["success"] for item in results)}
