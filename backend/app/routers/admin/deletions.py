"""Account deletion requests and former-user content links."""

import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...core.audit import record_security_event
from ...core.rbac import require_admin_permission
from ...core.security import timestamp
from ...database import get_db
from ...models import AccountDeletionRequest, FormerUserContentToken, RetainedContent, UserAccount
from ...notifications import send_account_deletion_outcome, send_former_user_content_verification
from .common import _audit
from ...schemas import AccountDeletionReviewInput
from ...services.account_deletion import delete_selected_content, owned_deletion_content

router = APIRouter(tags=["Admin"])


@router.get("/api/admin/account-deletion-requests")
def list_account_deletion_requests(
    status_filter: str = Query(default="pending", alias="status", pattern="^(pending|approved|rejected|all)$"),
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    _: UserAccount = Depends(require_admin_permission("manage_accounts")),
) -> dict:
    statement = select(AccountDeletionRequest)
    if status_filter != "all":
        statement = statement.where(AccountDeletionRequest.status == status_filter)
    total = int(db.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    rows = db.scalars(statement.order_by(AccountDeletionRequest.requested_at.desc(), AccountDeletionRequest.id.desc()).offset(offset).limit(limit)).all()
    return {"items": [{
        "id": row.id, "account_email": row.account_email, "account_role": row.account_role,
        "reason": row.reason, "requested_option": row.requested_option, "final_option": row.final_option,
        "requested_account_action": row.requested_account_action,
        "requested_content_action": row.requested_content_action,
        "requested_content_ids": json.loads(row.requested_content_ids or "[]"),
        "requested_visibility": row.requested_visibility,
        "requested_anonymize_content": row.requested_anonymize_content,
        "final_account_action": row.final_account_action,
        "final_content_action": row.final_content_action,
        "final_content_ids": json.loads(row.final_content_ids or "[]") if row.final_content_ids else None,
        "final_visibility": row.final_visibility,
        "final_anonymize_content": row.final_anonymize_content,
        "available_content": [
            {"content_type": kind, "content_id": content_id}
            for kind, ids in owned_deletion_content(db, db.get(UserAccount, row.account_id)).items()
            for content_id in sorted(ids)
        ] if row.account_id is not None and db.get(UserAccount, row.account_id) is not None else [],
        "notification_status": row.notification_status, "former_user_link_status": row.former_user_link_status,
        "former_user_email": row.former_user_email, "retained_content_count": int(db.scalar(select(func.count()).select_from(RetainedContent).where(RetainedContent.deletion_request_id == row.id)) or 0),
        "status": row.status, "requested_at": row.requested_at,
        "reviewed_at": row.reviewed_at, "reviewed_by_account_id": row.reviewed_by_account_id,
    } for row in rows], "total": total, "offset": offset, "limit": limit}


@router.patch("/api/admin/account-deletion-requests/{request_id}")
def review_account_deletion_request(
    request_id: int,
    payload: AccountDeletionReviewInput,
    request: Request,
    db: Session = Depends(get_db),
    actor: UserAccount = Depends(require_admin_permission("manage_accounts")),
) -> dict:
    deletion = db.scalar(select(AccountDeletionRequest).where(
        AccountDeletionRequest.id == request_id,
    ).with_for_update())
    if deletion is None:
        raise HTTPException(status_code=404, detail="Account deletion request not found.")
    if deletion.status != "pending" or deletion.account_id is None:
        raise HTTPException(status_code=409, detail="This deletion request has already been reviewed.")
    target = db.scalar(select(UserAccount).where(
        UserAccount.id == deletion.account_id,
    ).with_for_update())
    if target is None or target.status != "deletion_pending":
        raise HTTPException(status_code=409, detail="The requesting account is no longer awaiting deletion.")

    now = timestamp()
    note = payload.review_note.strip()
    if payload.status == "rejected":
        deletion.status = "rejected"
        deletion.reviewed_at = now
        deletion.reviewed_by_account_id = actor.id
        deletion.reason = ""
        target.status = "active"
        target.updated_at = now
        db.commit()
        _audit(db, request, actor, "account_deletion_rejected", str(deletion.id), note or "No review note")
        return {"id": deletion.id, "status": deletion.status, "account_status": target.status}

    if payload.content_action is not None:
        final_content_action = payload.content_action
    elif payload.deletion_option is not None:
        final_content_action = "retain_all" if payload.deletion_option == "anonymize" else "delete_all"
    else:
        final_content_action = deletion.requested_content_action

    if payload.deletion_option == "anonymize" and payload.content_action is None:
        final_anonymize = True
    elif payload.deletion_option == "complete" and payload.content_action is None:
        final_anonymize = False
    else:
        final_anonymize = (
            payload.anonymize_content
            if payload.anonymize_content is not None
            else deletion.requested_anonymize_content
        )
    final_visibility = payload.visibility or deletion.requested_visibility
    selected_items = (
        [item.model_dump() for item in payload.selected_content]
        if payload.selected_content is not None
        else json.loads(deletion.requested_content_ids or "[]")
    )
    if final_content_action == "delete_selected" and not selected_items:
        raise HTTPException(status_code=422, detail="Select at least one content item for the Admin's final selected-content decision.")
    if final_content_action != "delete_selected" and payload.selected_content:
        raise HTTPException(status_code=422, detail="Selected content is only valid with the selected-content decision.")

    requested_items = json.loads(deletion.requested_content_ids or "[]")
    scope_changed = (
        final_content_action != deletion.requested_content_action
        or (final_content_action == "delete_selected" and selected_items != requested_items)
    )
    if scope_changed and len(note) < 5:
        raise HTTPException(
            status_code=422,
            detail="Provide an Admin explanation of at least 5 characters when changing the user's requested deletion scope.",
        )

    deletion.final_account_action = "delete_account"
    deletion.final_content_action = final_content_action
    deletion.final_content_ids = json.dumps(selected_items if final_content_action == "delete_selected" else [], separators=(",", ":"))
    deletion.final_visibility = final_visibility
    deletion.final_anonymize_content = final_anonymize
    deletion.final_option = "complete" if final_content_action in {"delete_selected", "delete_all"} else "anonymize"
    deletion.status = "approved"
    deletion.reviewed_at = now
    deletion.reviewed_by_account_id = actor.id

    recipient_email = deletion.account_email
    deletion.former_user_email = recipient_email
    account_role = deletion.account_role
    retained_total = 0
    raw_token = None
    former_link_status = "not_required"
    try:
        retained_counts = delete_selected_content(
            db, target, deletion, final_content_action, selected_items,
            final_visibility, final_anonymize,
        )
        retained_total = sum(retained_counts.values())
        if retained_total:
            raw_token = secrets.token_urlsafe(48)
            db.add(FormerUserContentToken(
                deletion_request_id=deletion.id,
                token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
                expires_at=(datetime.now(timezone.utc) + timedelta(hours=48)).isoformat(),
                created_at=timestamp(),
            ))
            former_link_status = "pending"
        deletion.former_user_link_status = former_link_status
        # Commit account removal, retention receipts and recovery token atomically.
        db.commit()
    except Exception:
        db.rollback()
        raise

    if raw_token is not None:
        try:
            former_link_status = "sent" if send_former_user_content_verification(
                recipient_email, deletion.id, raw_token,
            ) else "not_configured"
        except Exception:
            former_link_status = "failed"
        deletion.former_user_link_status = former_link_status
        db.commit()

    notification_status = "not_configured"
    try:
        if send_account_deletion_outcome(
            recipient_email, deletion.id, account_role, deletion.final_option,
            content_action=final_content_action,
            visibility=final_visibility,
            anonymize_content=final_anonymize,
            retained_counts=retained_counts,
            admin_reason=note if scope_changed else "",
        ):
            notification_status = "sent"
    except Exception:
        notification_status = "failed"
    deletion.notification_status = notification_status
    db.commit()
    record_security_event(
        db, "admin_account_deletion_approved", request, account_id=actor.id,
        details=(f"deletion_request_id={deletion.id}; content_action={final_content_action}; "
                 f"scope_changed={scope_changed}; admin_reason={note if scope_changed else 'not_required'}"),
    )
    return {
        "id": deletion.id, "status": "approved",
        "deleted": final_content_action in {"delete_all", "delete_selected"},
        "final_option": deletion.final_option, "final_content_action": final_content_action,
        "final_visibility": final_visibility, "final_anonymize_content": final_anonymize,
        "anonymized": final_anonymize,
        "retained_counts": retained_counts, "notification_status": notification_status,
        "former_user_link_status": former_link_status,
    }


@router.post("/api/admin/account-deletion-requests/{request_id}/former-user-link")
def issue_former_user_content_link(
    request_id: int,
    request: Request,
    db: Session = Depends(get_db),
    actor: UserAccount = Depends(require_admin_permission("manage_accounts")),
) -> dict:
    deletion = db.scalar(select(AccountDeletionRequest).where(
        AccountDeletionRequest.id == request_id,
    ).with_for_update())
    if deletion is None or deletion.status != "approved" or deletion.account_id is not None:
        raise HTTPException(status_code=404, detail="Approved former-user deletion record not found.")
    retained_count = int(db.scalar(select(func.count()).select_from(RetainedContent).where(
        RetainedContent.deletion_request_id == deletion.id,
    )) or 0)
    if retained_count == 0:
        raise HTTPException(status_code=409, detail="There is no retained content requiring a former-user link.")
    recipient = deletion.former_user_email
    if not recipient:
        raise HTTPException(status_code=409, detail="A former-user email address is not available.")
    now = timestamp()
    db.query(FormerUserContentToken).filter(
        FormerUserContentToken.deletion_request_id == deletion.id,
        FormerUserContentToken.consumed_at.is_(None),
    ).update({"consumed_at": now}, synchronize_session=False)
    raw_token = secrets.token_urlsafe(48)
    db.add(FormerUserContentToken(
        deletion_request_id=deletion.id,
        token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
        expires_at=(datetime.now(timezone.utc) + timedelta(hours=48)).isoformat(),
        created_at=now,
    ))
    deletion.former_user_link_status = "pending"
    db.commit()
    delivery_status = "not_configured"
    try:
        sent = send_former_user_content_verification(recipient, deletion.id, raw_token)
        delivery_status = "sent" if sent else "not_configured"
    except Exception:
        delivery_status = "failed"
    deletion.former_user_link_status = delivery_status
    db.commit()
    _audit(db, request, actor, "former_user_content_link_issued", str(deletion.id), delivery_status)
    return {"deletion_request_id": deletion.id, "former_user_link_status": delivery_status}
