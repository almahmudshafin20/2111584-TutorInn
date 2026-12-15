"""Admin view and removal of tutoring requests."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ...core.rbac import require_admin_permission
from ...database import get_db
from ...models import LearningPost, Student, Tutor, UserAccount
from .common import _audit, _moderation_reason
from ...services.admin_content import remove_tutoring_request
from ...services.admin_queries import filter_created_range

router = APIRouter(tags=["Admin"])


@router.get("/api/admin/requests")
def admin_requests(
    status_filter: str | None = Query(default=None, alias="status", max_length=20),
    q: str = Query(default="", max_length=120),
    owner_account_id: int | None = Query(default=None, ge=1),
    post_type: str | None = Query(default=None, pattern="^(student|tutor)$"),
    created_from: date | None = Query(default=None),
    created_to: date | None = Query(default=None),
    offset: int = Query(default=0, ge=0, le=100000), limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db), _: UserAccount = Depends(require_admin_permission("view_requests")),
) -> dict:
    statement = select(LearningPost)
    if status_filter:
        statement = statement.where(LearningPost.status == status_filter)
    if post_type:
        statement = statement.where(LearningPost.post_type == post_type)
    if q.strip():
        needle = "%" + q.strip().replace("%", "\\%").replace("_", "\\_") + "%"
        statement = statement.where(or_(LearningPost.author_name.ilike(needle), LearningPost.subject.ilike(needle)))
    if owner_account_id:
        student_profiles = select(Student.id).where(Student.account_id == owner_account_id)
        tutor_profiles = select(Tutor.id).where(Tutor.account_id == owner_account_id)
        statement = statement.where(or_(
            (LearningPost.author_profile_type == "student") & LearningPost.author_profile_id.in_(student_profiles),
            (LearningPost.author_profile_type == "tutor") & LearningPost.author_profile_id.in_(tutor_profiles),
        ))
    if created_from and created_to and created_from > created_to:
        raise HTTPException(status_code=422, detail="The start date must not be after the end date.")
    statement = filter_created_range(statement, LearningPost.created_at, created_from, created_to)
    total = int(db.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    rows = db.scalars(statement.order_by(LearningPost.id.desc()).offset(offset).limit(limit)).all()
    return {"items": [{
        "id": row.id, "type": row.post_type, "author": row.author_name, "subjects": row.subjects,
        "level": row.level, "status": row.status, "created_at": row.created_at,
    } for row in rows], "total": total, "offset": offset, "limit": limit}


@router.post("/api/admin/requests/{post_id}/remove")
def admin_remove_tutoring_request(post_id: int, payload: dict, request: Request, db: Session = Depends(get_db),
                                  actor: UserAccount = Depends(require_admin_permission("moderate_learning"))) -> dict:
    reason = _moderation_reason(payload, "removing a tutoring request")
    if not remove_tutoring_request(db, post_id):
        raise HTTPException(status_code=404, detail="Tutoring request not found.")
    db.commit()
    _audit(db, request, actor, "request_removed", str(post_id), reason)
    return {"removed": True, "post_id": post_id}


@router.post("/api/admin/requests/bulk-remove")
def admin_bulk_remove_tutoring_requests(payload: dict, request: Request, db: Session = Depends(get_db),
                                        actor: UserAccount = Depends(require_admin_permission("moderate_learning"))) -> dict:
    ids = payload.get("post_ids")
    reason = _moderation_reason(payload, "removing tutoring requests")
    if not isinstance(ids, list) or not ids or len(ids) > 50 or any(type(i) is not int for i in ids) or len(ids) != len(set(ids)):
        raise HTTPException(status_code=422, detail="Select between 1 and 50 unique tutoring request IDs.")
    results = []
    for post_id in ids:
        if remove_tutoring_request(db, post_id):
            results.append({"post_id": post_id, "success": True})
        else:
            results.append({"post_id": post_id, "success": False, "error": "Tutoring request not found."})
    db.commit()
    for result in results:
        if result["success"]:
            _audit(db, request, actor, "request_removed", str(result["post_id"]), reason)
    return {"results": results, "succeeded": sum(item["success"] for item in results),
            "failed": sum(not item["success"] for item in results)}
