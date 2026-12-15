"""Tutor verification review and the decisions log."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ...core.rbac import require_admin_permission
from ...core.security import timestamp
from ...database import get_db
from ...models import SecurityEvent, Tutor, TutorVerification, UserAccount
from .common import _audit
from ...services.admin_queries import filter_created_range, role_account_labels

router = APIRouter(tags=["Admin"])


@router.get("/api/admin/tutors")
def admin_tutors(
    verification_status: str | None = Query(default=None, pattern="^(pending|approved|rejected)$"),
    account_status: str | None = Query(default=None, pattern="^(active|banned|suspended)$"),
    q: str = Query(default="", max_length=120),
    created_from: date | None = Query(default=None),
    created_to: date | None = Query(default=None),
    offset: int = Query(default=0, ge=0, le=100000), limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db), _: UserAccount = Depends(require_admin_permission("view_tutors")),
) -> dict:
    statement = select(Tutor, TutorVerification, UserAccount).outerjoin(TutorVerification, TutorVerification.tutor_id == Tutor.id).outerjoin(UserAccount, UserAccount.id == Tutor.account_id)
    if verification_status == "pending":
        statement = statement.where(or_(TutorVerification.id.is_(None), TutorVerification.status == "pending"))
    elif verification_status:
        statement = statement.where(TutorVerification.status == verification_status)
    if account_status:
        statement = statement.where(UserAccount.status == account_status)
    if q.strip():
        needle = "%" + q.strip().replace("%", "\\%").replace("_", "\\_") + "%"
        statement = statement.where(or_(Tutor.full_name.ilike(needle), Tutor.email.ilike(needle), UserAccount.email.ilike(needle)))
    if created_from and created_to and created_from > created_to:
        raise HTTPException(status_code=422, detail="The start date must not be after the end date.")
    statement = filter_created_range(statement, UserAccount.created_at, created_from, created_to)
    total = int(db.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    rows = db.execute(statement.order_by(Tutor.id.desc()).offset(offset).limit(limit)).all()
    return {"items": [{
        "id": tutor.id, "account_id": account.id if account else None, "account_status": account.status if account else "legacy", "full_name": tutor.full_name, "email": tutor.email, "phone_number": tutor.phone_number,
        "subjects": tutor.subjects, "teaching_level": tutor.teaching_level, "experience_years": tutor.experience_years,
        "hourly_rate": tutor.hourly_rate, "bio": tutor.bio,
        "verification_status": verification.status if verification else "pending",
        "reviewed_at": verification.reviewed_at if verification else None,
        "review_note": verification.review_note if verification else "",
    } for tutor, verification, account in rows], "total": total, "offset": offset, "limit": limit}


@router.patch("/api/admin/tutors/{tutor_id}/verification")
def review_tutor(tutor_id: int, payload: dict, request: Request, db: Session = Depends(get_db),
                 actor: UserAccount = Depends(require_admin_permission("manage_tutor_verification"))) -> dict:
    status_value = payload.get("status")
    note = str(payload.get("note", "")).strip()
    if status_value not in {"approved", "rejected", "pending"} or len(note) > 1000:
        raise HTTPException(status_code=422, detail="Choose pending, approved or rejected and a note up to 1000 characters.")
    tutor = db.get(Tutor, tutor_id)
    if tutor is None:
        raise HTTPException(status_code=404, detail="Tutor profile not found.")
    verification = db.scalar(select(TutorVerification).where(TutorVerification.tutor_id == tutor_id))
    if verification is None:
        verification = TutorVerification(tutor_id=tutor_id, status=status_value)
        db.add(verification)
    verification.status = status_value
    verification.reviewer_account_id = actor.id
    verification.reviewed_at = timestamp()
    verification.review_note = note
    db.commit()
    _audit(db, request, actor, "tutor_verification_changed", str(tutor_id), f"{status_value}; {note}")
    return {"tutor_id": tutor_id, "status": verification.status, "reviewed_at": verification.reviewed_at,
            "reviewer_account_id": actor.id, "note": verification.review_note}


@router.get("/api/admin/decisions")
def admin_decisions(db: Session = Depends(get_db),
                    _: UserAccount = Depends(require_admin_permission("view_activity"))) -> dict:
    """Who approved, rejected, left pending or suspended what, grouped for the Decisions view."""
    tutor_rows = db.execute(
        select(Tutor, TutorVerification, UserAccount)
        .outerjoin(TutorVerification, TutorVerification.tutor_id == Tutor.id)
        .outerjoin(UserAccount, UserAccount.id == Tutor.account_id)
        .order_by(Tutor.id)
    ).all()
    action_rows = db.scalars(
        select(SecurityEvent)
        .where(SecurityEvent.event_type.in_(["admin_account_status_changed", "admin_bulk_account_status_changed"]))
        .order_by(SecurityEvent.created_at.desc(), SecurityEvent.id.desc())
        .limit(300)
    ).all()
    interest_rows = db.scalars(
        select(SecurityEvent)
        .where(SecurityEvent.event_type.in_(["admin_interest_approved", "admin_interest_rejected", "admin_interest_review_changed"]))
        .order_by(SecurityEvent.created_at.desc(), SecurityEvent.id.desc())
        .limit(300)
    ).all()
    target_ids = set()
    for row in action_rows:
        head = row.attempted_email.split(":", 1)[0]
        if head.isdigit():
            target_ids.add(int(head))
    target_roles = {int(i): (r, e) for i, r, e in db.execute(
        select(UserAccount.id, UserAccount.role, UserAccount.email).where(UserAccount.id.in_(target_ids))
    ).all()} if target_ids else {}
    actor_ids = {v.reviewer_account_id for _, v, _ in tutor_rows if v and v.reviewer_account_id}
    actor_ids |= {row.account_id for row in action_rows if row.account_id}
    actor_ids |= {row.account_id for row in interest_rows if row.account_id}
    labels = role_account_labels(db, actor_ids)

    def actor(account_id: int | None) -> dict:
        info = labels.get(account_id) if account_id else None
        return {"label": info["label"] if info else None, "email": info["email"] if info else None}

    tutors = [{
        "tutor_id": tutor.id,
        "full_name": tutor.full_name,
        "email": account.email if account else "",
        "status": verification.status if verification else "pending",
        "reviewed_at": verification.reviewed_at if verification else None,
        "review_note": verification.review_note if verification else "",
        "actor": actor(verification.reviewer_account_id if verification else None),
    } for tutor, verification, account in tutor_rows]

    actions = []
    for row in action_rows:
        raw = row.details.split("reason=", 1)[1] if "reason=" in row.details else ""
        head, _, note = raw.partition(";")
        previous_status, new_status = None, head.strip()
        if " -> " in head:
            previous_status, new_status = [part.strip() for part in head.split("->", 1)]
        head_id = row.attempted_email.split(":", 1)[0]
        target_role = target_roles.get(int(head_id), (None, None))[0] if head_id.isdigit() else None
        actions.append({
            "id": row.id,
            "target": row.attempted_email,
            "target_role": target_role,
            "previous_status": previous_status,
            "status": new_status,
            "note": note.strip(),
            "created_at": row.created_at,
            "actor": actor(row.account_id),
        })
    interests = [{
        "id": row.id,
        "status": (row.details.split("reason=", 1)[1].split(";", 1)[0].split("->")[-1].strip().lower()
                   if row.event_type == "admin_interest_review_changed" and "->" in row.details
                   else ("approved" if row.event_type == "admin_interest_approved" else "rejected")),
        "target": row.attempted_email,
        "note": row.details.split("reason=", 1)[1] if "reason=" in row.details else "",
        "created_at": row.created_at,
        "actor": actor(row.account_id),
    } for row in interest_rows]
    return {"tutors": tutors, "account_actions": actions, "interest_decisions": interests}


@router.post("/api/admin/tutors/bulk-verification")
def bulk_review_tutors(payload: dict, request: Request, db: Session = Depends(get_db),
                       actor: UserAccount = Depends(require_admin_permission("manage_tutor_verification"))) -> dict:
    status_value = payload.get("status")
    note = str(payload.get("note", "")).strip()
    tutor_ids = payload.get("tutor_ids")
    if status_value not in {"approved", "rejected", "pending"} or len(note) > 1000:
        raise HTTPException(status_code=422, detail="Choose pending, approved or rejected and a note up to 1000 characters.")
    if not isinstance(tutor_ids, list) or not tutor_ids or len(tutor_ids) > 200 or not all(isinstance(item, int) and not isinstance(item, bool) for item in tutor_ids):
        raise HTTPException(status_code=422, detail="Select between 1 and 200 tutors.")
    results = []
    for tutor_id in dict.fromkeys(tutor_ids):
        if db.get(Tutor, tutor_id) is None:
            results.append({"tutor_id": tutor_id, "success": False, "error": "Tutor profile not found."})
            continue
        verification = db.scalar(select(TutorVerification).where(TutorVerification.tutor_id == tutor_id))
        if verification is None:
            verification = TutorVerification(tutor_id=tutor_id, status=status_value)
            db.add(verification)
        verification.status = status_value
        verification.reviewer_account_id = actor.id
        verification.reviewed_at = timestamp()
        verification.review_note = note
        results.append({"tutor_id": tutor_id, "success": True, "status": status_value})
    db.commit()
    for result in results:
        if result["success"]:
            _audit(db, request, actor, "tutor_verification_changed", str(result["tutor_id"]), f"{status_value}; {note}")
    return {"results": results, "succeeded": sum(item["success"] for item in results),
            "failed": sum(not item["success"] for item in results)}
