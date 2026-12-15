"""Admin account management: list, detail, roles, sessions and status."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ...core.rbac import require_admin_permission
from ...core.security import timestamp
from ...database import get_db
from ...models import LearningGroup, LearningGroupMember, LearningPost, PersonalLearningTask, RefreshSession, SecurityEvent, Student, Tutor, UserAccount
from .common import _audit
from ...services.admin_queries import account_payload, filter_created_range

router = APIRouter(tags=["Admin"])


@router.get("/api/admin/users")
def admin_users(
    role: str | None = Query(default=None, pattern="^(student|tutor|admin|moderator)$"),
    status_filter: str | None = Query(default=None, alias="status", pattern="^(active|banned|suspended|deletion_pending)$"),
    q: str = Query(default="", max_length=120),
    created_from: date | None = Query(default=None),
    created_to: date | None = Query(default=None),
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db), _: UserAccount = Depends(require_admin_permission("view_users")),
) -> dict:
    statement = select(UserAccount).outerjoin(Student, Student.account_id == UserAccount.id).outerjoin(Tutor, Tutor.account_id == UserAccount.id)
    if role:
        statement = statement.where(UserAccount.role == role)
    if status_filter:
        statement = statement.where(UserAccount.status == status_filter)
    if q.strip():
        needle = "%" + q.strip().replace("%", "\\%").replace("_", "\\_") + "%"
        statement = statement.where(or_(UserAccount.email.ilike(needle), Student.full_name.ilike(needle), Tutor.full_name.ilike(needle)))
    if created_from and created_to and created_from > created_to:
        raise HTTPException(status_code=422, detail="The start date must not be after the end date.")
    statement = filter_created_range(statement, UserAccount.created_at, created_from, created_to)
    total = int(db.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    rows = db.scalars(statement.order_by(UserAccount.created_at.desc(), UserAccount.id.desc()).offset(offset).limit(limit)).all()
    return {"items": [account_payload(row, db) for row in rows], "total": total, "offset": offset, "limit": limit}


@router.get("/api/admin/users/{account_id}")
def admin_user_detail(account_id: int, request: Request, db: Session = Depends(get_db),
                      actor: UserAccount = Depends(require_admin_permission("view_users"))) -> dict:
    target = db.get(UserAccount, account_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    _audit(db, request, actor, "user_inspected", str(target.id))
    activity = db.scalars(select(SecurityEvent).where(
        or_(
            SecurityEvent.account_id == target.id,
            SecurityEvent.attempted_email == target.email,
            SecurityEvent.details.ilike(f"%target={target.id}%"),
        )
    ).order_by(SecurityEvent.created_at.desc()).limit(30)).all()
    sessions = db.scalars(select(RefreshSession).where(
        RefreshSession.account_id == target.id,
        RefreshSession.revoked_at.is_(None),
        RefreshSession.expires_at > timestamp(),
    ).order_by(RefreshSession.last_used_at.desc()).limit(50)).all()
    student = db.scalar(select(Student).where(Student.account_id == target.id))
    tutor = db.scalar(select(Tutor).where(Tutor.account_id == target.id))
    profile_id = student.id if student else tutor.id if tutor else None
    profile_type = "student" if student else "tutor" if tutor else None
    authored_posts = []
    if profile_id is not None and profile_type is not None:
        authored_posts = db.scalars(select(LearningPost).where(
            LearningPost.author_profile_id == profile_id,
            LearningPost.author_profile_type == profile_type,
        ).order_by(LearningPost.created_at.desc()).limit(20)).all()
    owned_groups = db.scalars(select(LearningGroup).where(LearningGroup.owner_account_id == target.id).order_by(LearningGroup.created_at.desc()).limit(20)).all()
    member_groups = db.execute(select(LearningGroup, LearningGroupMember).join(
        LearningGroupMember, LearningGroupMember.group_id == LearningGroup.id
    ).where(LearningGroupMember.student_account_id == target.id).order_by(LearningGroup.created_at.desc()).limit(20)).all()
    records = {
        "tutoring_posts": [{"id": row.id, "subject": row.subject, "status": row.status, "created_at": row.created_at} for row in authored_posts],
        "personal_tasks": int(db.scalar(select(func.count()).select_from(PersonalLearningTask).where(PersonalLearningTask.owner_account_id == target.id)) or 0),
        "owned_groups": [{"id": row.id, "name": row.name, "created_at": row.created_at} for row in owned_groups],
        "group_memberships": [{"id": group.id, "name": group.name, "owner_account_id": group.owner_account_id, "joined_at": membership.joined_at} for group, membership in member_groups],
    }
    return {**account_payload(target, db), "records": records, "recent_activity": [
        {"event_type": item.event_type, "created_at": item.created_at, "details": item.details, "ip_address": item.ip_address, "user_agent": item.user_agent}
        for item in activity
    ], "active_sessions": [{
        "id": item.id, "created_at": item.created_at, "last_used_at": item.last_used_at,
        "expires_at": item.expires_at, "user_agent": item.user_agent, "ip_address": item.ip_address,
    } for item in sessions]}


@router.post("/api/admin/users/{account_id}/admin-role")
def grant_admin_role(account_id: int, payload: dict, request: Request, db: Session = Depends(get_db),
                     actor: UserAccount = Depends(require_admin_permission("manage_admin_roles"))) -> dict:
    reason = str(payload.get("reason", "")).strip()
    if len(reason) < 5 or len(reason) > 500:
        raise HTTPException(status_code=422, detail="Provide a reason between 5 and 500 characters.")
    target = db.get(UserAccount, account_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    if target.role == "admin":
        raise HTTPException(status_code=409, detail="This account already has Admin access.")
    if not actor.is_first_admin:
        raise HTTPException(status_code=403, detail="Only the designated First Admin can grant Admin access. Use a Moderator invitation for other privileged access.")
    previous_role = target.role
    target.role = "admin"
    db.query(RefreshSession).filter(RefreshSession.account_id == target.id,
        RefreshSession.revoked_at.is_(None)).update({"revoked_at": timestamp()}, synchronize_session=False)
    db.commit()
    _audit(db, request, actor, "admin_role_granted", str(target.id),
           f"previous_role={previous_role}; reason={reason}")
    db.refresh(target)
    return account_payload(target, db)


@router.delete("/api/admin/users/{account_id}/admin-role")
def revoke_admin_role(account_id: int, payload: dict, request: Request, db: Session = Depends(get_db),
                      actor: UserAccount = Depends(require_admin_permission("manage_admin_roles"))) -> dict:
    reason = str(payload.get("reason", "")).strip()
    if len(reason) < 5 or len(reason) > 500:
        raise HTTPException(status_code=422, detail="Provide a reason between 5 and 500 characters.")
    target = db.get(UserAccount, account_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    if target.role != "admin":
        raise HTTPException(status_code=409, detail="This account does not have Admin access.")
    if target.is_first_admin:
        raise HTTPException(status_code=403, detail="The designated First Admin account is protected and cannot be demoted.")
    active_admins = int(db.scalar(select(func.count()).select_from(UserAccount).where(
        UserAccount.role == "admin", UserAccount.status == "active"
    )) or 0)
    if active_admins <= 1 and target.status == "active":
        raise HTTPException(status_code=409, detail="The last active Admin cannot be demoted.")
    if target.id == actor.id:
        raise HTTPException(status_code=403, detail="You cannot revoke your own Admin access.")
    grant = db.scalar(select(SecurityEvent).where(
        SecurityEvent.event_type == "admin_admin_role_granted",
        SecurityEvent.attempted_email == str(target.id),
    ).order_by(SecurityEvent.id.desc()).limit(1))
    if grant is None or "previous_role=" not in grant.details:
        raise HTTPException(status_code=409, detail="This Admin account has no reversible role-grant record.")
    previous_role = grant.details.split("previous_role=", 1)[1].split(";", 1)[0].strip()
    if previous_role not in {"student", "tutor"}:
        raise HTTPException(status_code=409, detail="The previous account role cannot be safely restored.")
    target.role = previous_role
    db.query(RefreshSession).filter(RefreshSession.account_id == target.id,
        RefreshSession.revoked_at.is_(None)).update({"revoked_at": timestamp()}, synchronize_session=False)
    db.commit()
    _audit(db, request, actor, "admin_role_revoked", str(target.id),
           f"restored_role={previous_role}; reason={reason}")
    db.refresh(target)
    return account_payload(target, db)


@router.delete("/api/admin/users/{account_id}/sessions/{session_id}")
def revoke_account_session(account_id: int, session_id: int, request: Request,
                           db: Session = Depends(get_db),
                           actor: UserAccount = Depends(require_admin_permission("manage_accounts"))) -> dict:
    target = db.get(UserAccount, account_id)
    session = db.get(RefreshSession, session_id)
    if target is None or session is None or session.account_id != account_id:
        raise HTTPException(status_code=404, detail="Account session not found.")
    if session.revoked_at is not None:
        raise HTTPException(status_code=409, detail="This session has already been revoked.")
    session.revoked_at = timestamp()
    db.commit()
    _audit(db, request, actor, "account_session_revoked", str(account_id),
           f"session_id={session_id}; reason=Admin security investigation")
    return {"revoked": True, "session_id": session_id}


@router.patch("/api/admin/users/{account_id}/status")
def update_user_status(
    account_id: int, payload: dict, request: Request, db: Session = Depends(get_db),
    actor: UserAccount = Depends(require_admin_permission("manage_accounts")),
) -> dict:
    status_value = payload.get("status")
    reason = str(payload.get("reason", "")).strip()
    if status_value not in {"active", "banned", "suspended"}:
        raise HTTPException(status_code=422, detail="Status must be active, banned or suspended.")
    if len(reason) < 5 or len(reason) > 500:
        raise HTTPException(status_code=422, detail="Provide a moderation reason between 5 and 500 characters.")
    target = db.get(UserAccount, account_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    if target.status == "deletion_pending":
        raise HTTPException(status_code=409, detail="Review the pending account deletion request instead of changing this account status directly.")
    if target.is_first_admin:
        raise HTTPException(status_code=403, detail="The designated First Admin account is protected from suspension or moderation.")
    if target.id == actor.id or target.role == "admin":
        raise HTTPException(status_code=409, detail="Admin accounts and your own account cannot be moderated here.")
    previous = target.status
    target.status = status_value
    target.updated_at = timestamp()
    if status_value != "active":
        sessions = db.scalars(select(RefreshSession).where(
            RefreshSession.account_id == target.id, RefreshSession.revoked_at.is_(None)
        )).all()
        now = timestamp()
        for session in sessions:
            session.revoked_at = now
    db.commit()
    _audit(db, request, actor, "account_status_changed", f"{target.id}:{target.email}",
           f"{previous} -> {status_value}; {reason}")
    return account_payload(target, db)


@router.post("/api/admin/users/bulk-status")
def bulk_user_status(payload: dict, request: Request, db: Session = Depends(get_db),
                     actor: UserAccount = Depends(require_admin_permission("manage_accounts"))) -> dict:
    ids = payload.get("account_ids")
    status_value = payload.get("status")
    reason = str(payload.get("reason", "")).strip()
    if not isinstance(ids, list) or not ids or len(ids) > 50 or any(type(i) is not int for i in ids) or len(ids) != len(set(ids)):
        raise HTTPException(status_code=422, detail="Select between 1 and 50 unique account IDs.")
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
        target.status = status_value
        target.updated_at = timestamp()
        if status_value != "active":
            for session in db.scalars(select(RefreshSession).where(
                RefreshSession.account_id == target.id, RefreshSession.revoked_at.is_(None)
            )).all():
                session.revoked_at = timestamp()
        results.append({"account_id": account_id, "success": True})
    db.commit()
    for result in results:
        if result["success"]:
            _audit(db, request, actor, "bulk_account_status_changed", str(result["account_id"]),
                   f"{status_value}; {reason}")
    return {"results": results, "succeeded": sum(item["success"] for item in results),
            "failed": sum(not item["success"] for item in results)}
