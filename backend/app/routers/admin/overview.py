"""Admin overview statistics."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ...core.rbac import require_admin_permission
from ...database import get_db
from ...models import LearningGroup, LearningPost, Student, Tutor, TutorVerification, UserAccount, read_subjects

router = APIRouter(tags=["Admin"])


@router.get(
    "/api/admin/overview",
    summary="Admin overview statistics",
    description=(
        "Dashboard numbers for Admins: totals of students, tutors, learning posts and groups, tutor "
        "verifications waiting for review, open and accepted student requests, account status counts, and 7-day `trends` that compare the last "
        "7 days with the 7 days before. Needs the `view_dashboard` Admin permission."
    ),
)
def admin_overview(db: Session = Depends(get_db), _: UserAccount = Depends(require_admin_permission("view_dashboard"))) -> dict:
    count = lambda model: int(db.scalar(select(func.count()).select_from(model)) or 0)
    now = datetime.now(timezone.utc)
    current_start = (now - timedelta(days=7)).isoformat()
    previous_start = (now - timedelta(days=14)).isoformat()
    def period_count(model, start: str, end: str | None = None, role: str | None = None) -> int:
        statement = select(func.count()).select_from(model).where(model.created_at >= start)
        if end is not None:
            statement = statement.where(model.created_at < end)
        if role is not None:
            statement = statement.where(UserAccount.role == role)
        return int(db.scalar(statement) or 0)
    trends = {}
    for key, model, role in (("students", UserAccount, "student"), ("tutors", UserAccount, "tutor"),
                             ("tutoring_requests", LearningPost, None)):
        current = period_count(model, current_start, role=role)
        previous = period_count(model, previous_start, current_start, role=role)
        trends[key] = {"last_7_days": current, "previous_7_days": previous, "change": current - previous}
    return {
        "students": count(Student), "tutors": count(Tutor), "tutoring_requests": count(LearningPost),
        "trends": trends,
        "total_accounts": count(UserAccount),
        "main_resource_records": count(LearningPost),
        "groups": count(LearningGroup),
        "new_users_last_7_days": int(db.scalar(select(func.count()).select_from(UserAccount).where(UserAccount.created_at >= current_start)) or 0),
        "active_accounts": int(db.scalar(select(func.count()).select_from(UserAccount).where(UserAccount.status == "active")) or 0),
        "banned_accounts": int(db.scalar(select(func.count()).select_from(UserAccount).where(UserAccount.status == "banned")) or 0),
        "suspended_accounts": int(db.scalar(select(func.count()).select_from(UserAccount).where(UserAccount.status == "suspended")) or 0),
        "deletion_pending_accounts": int(db.scalar(select(func.count()).select_from(UserAccount).where(UserAccount.status == "deletion_pending")) or 0),
        "pending_tutor_reviews": int(db.scalar(select(func.count()).select_from(Tutor).outerjoin(TutorVerification).where(
            or_(TutorVerification.id.is_(None), TutorVerification.status == "pending")
        )) or 0),
        "open_student_requests": int(db.scalar(select(func.count()).select_from(LearningPost).where(
            LearningPost.post_type == "student", func.lower(LearningPost.status).notin_(["accepted", "completed"])
        )) or 0),
        "accepted_student_requests": int(db.scalar(select(func.count()).select_from(LearningPost).where(
            LearningPost.post_type == "student", func.lower(LearningPost.status) == "accepted"
        )) or 0),
        "student_status": {
            status_name: int(db.scalar(select(func.count()).select_from(UserAccount).where(
                UserAccount.role == "student", UserAccount.status == status_name)) or 0)
            for status_name in ("active", "banned", "suspended")
        },
        "student_profiles_total": count(Student),
        "student_profiles_complete": sum(
            1 for student in db.scalars(select(Student)).all()
            if (student.education_level or "").strip() and read_subjects(student.subjects_json, student.preferred_subjects)
        ),
    }
