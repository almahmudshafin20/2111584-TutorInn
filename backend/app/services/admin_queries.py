"""Read helpers used by Admin routes: account payloads, date filters and role labels."""

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Student, Tutor, TutorVerification, UserAccount


def account_payload(account: UserAccount, db: Session) -> dict:
    student = db.scalar(select(Student).where(Student.account_id == account.id))
    tutor = db.scalar(select(Tutor).where(Tutor.account_id == account.id))
    profile = None
    if student:
        profile = {"id": student.id, "full_name": student.full_name, "education_level": student.education_level, "subjects": student.subjects}
    elif tutor:
        verification = db.scalar(select(TutorVerification).where(TutorVerification.tutor_id == tutor.id))
        profile = {
            "id": tutor.id, "full_name": tutor.full_name, "subjects": tutor.subjects,
            "teaching_level": tutor.teaching_level, "experience_years": tutor.experience_years,
            "verification_status": verification.status if verification else "pending",
        }
    return {"id": account.id, "email": account.email, "role": account.role, "status": account.status, "is_first_admin": account.is_first_admin,
            "created_at": account.created_at, "updated_at": account.updated_at, "profile": profile}


def filter_created_range(statement, column, created_from: date | None, created_to: date | None):
    if created_from:
        statement = statement.where(column >= created_from.isoformat())
    if created_to:
        statement = statement.where(column < (created_to + timedelta(days=1)).isoformat())
    return statement


def role_account_labels(db: Session, account_ids: set[int]) -> dict[int, dict]:
    """Label accounts by role and position within that role, with the email.

    Accounts are numbered per role in creation order, so the First Admin is
    Admin #1 and demo-admin-1 reads 'Admin #2'. Students and Tutors are numbered
    from #1 in creation order.
    """
    if not account_ids:
        return {}
    labels: dict[int, dict] = {}
    counters: dict[str, int] = {}
    for account_id, email, role in db.execute(
        select(UserAccount.id, UserAccount.email, UserAccount.role).order_by(UserAccount.id)
    ).all():
        counters[role] = counters.get(role, 0) + 1
        if account_id in account_ids:
            labels[int(account_id)] = {"label": f"{str(role).capitalize()} #{counters[role]}", "email": email}
    return labels
