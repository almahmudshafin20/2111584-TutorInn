"""Audited CSV exports."""

import csv
import io
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import String, cast, or_, select
from sqlalchemy.orm import Session

from ...core.rbac import require_admin_permission
from ...database import get_db
from ...models import GroupLearningTask, GroupTaskAssignment, LearningGroup, LearningPost, PersonalLearningTask, SecurityEvent, Student, Tutor, UserAccount
from .common import _audit
from ...services.csv_export import csv_cell

router = APIRouter(tags=["Admin"])


@router.get("/api/admin/export/{kind}")
def export_admin_data(
    kind: str, request: Request,
    q: str = Query(default="", max_length=120),
    role: str | None = Query(default=None, pattern="^(student|tutor|admin)$"),
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    account_id: int | None = Query(default=None, ge=1),
    scope: str = Query(default="all", pattern="^(all|personal|group)$"),
    owner_account_id: int | None = Query(default=None, ge=1),
    created_from: date | None = Query(default=None),
    created_to: date | None = Query(default=None),
    limit: int = Query(default=10000, ge=1, le=10000),
    db: Session = Depends(get_db),
    actor: UserAccount = Depends(require_admin_permission("export_data")),
) -> StreamingResponse:
    if kind not in {"users", "posts", "tasks", "activity"}:
        raise HTTPException(status_code=404, detail="Supported exports are users, posts, tasks and activity.")
    if created_from and created_to and created_from > created_to:
        raise HTTPException(status_code=422, detail="The start date must not be after the end date.")
    start_value = created_from.isoformat() if created_from else None
    end_value = (created_to + timedelta(days=1)).isoformat() if created_to else None
    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output)
    exported_rows = 0
    if kind == "users":
        writer.writerow(["account_id", "email", "role", "status", "created_at"])
        statement = select(UserAccount)
        if role:
            statement = statement.where(UserAccount.role == role)
        if status_filter:
            statement = statement.where(UserAccount.status == status_filter)
        if q.strip():
            needle = "%" + q.strip().replace("%", "\\%").replace("_", "\\_") + "%"
            student_matches = select(Student.account_id).where(Student.full_name.ilike(needle))
            tutor_matches = select(Tutor.account_id).where(Tutor.full_name.ilike(needle))
            statement = statement.where(or_(UserAccount.email.ilike(needle),
                UserAccount.id.in_(student_matches), UserAccount.id.in_(tutor_matches)))
        if start_value:
            statement = statement.where(UserAccount.created_at >= start_value)
        if end_value:
            statement = statement.where(UserAccount.created_at < end_value)
        rows = db.scalars(statement.order_by(UserAccount.id.desc()).limit(limit)).all()
        for row in rows:
            writer.writerow([row.id, csv_cell(row.email), csv_cell(row.role), csv_cell(row.status), csv_cell(row.created_at)])
        exported_rows = len(rows)
    elif kind == "posts":
        writer.writerow(["post_id", "post_type", "author_profile_id", "author_profile_type", "author_name", "subject", "level", "status", "created_at"])
        statement = select(LearningPost)
        if status_filter:
            statement = statement.where(LearningPost.status == status_filter)
        if role in {"student", "tutor"}:
            statement = statement.where(LearningPost.author_profile_type == role)
        if account_id:
            student_ids = select(Student.id).where(Student.account_id == account_id)
            tutor_ids = select(Tutor.id).where(Tutor.account_id == account_id)
            statement = statement.where(or_(
                (LearningPost.author_profile_type == "student") & LearningPost.author_profile_id.in_(student_ids),
                (LearningPost.author_profile_type == "tutor") & LearningPost.author_profile_id.in_(tutor_ids),
            ))
        if q.strip():
            needle = "%" + q.strip().replace("%", "\\%").replace("_", "\\_") + "%"
            statement = statement.where(or_(LearningPost.author_name.ilike(needle), LearningPost.subject.ilike(needle),
                LearningPost.level.ilike(needle), cast(LearningPost.id, String).ilike(needle)))
        if start_value:
            statement = statement.where(LearningPost.created_at >= start_value)
        if end_value:
            statement = statement.where(LearningPost.created_at < end_value)
        rows = db.scalars(statement.order_by(LearningPost.id.desc()).limit(limit)).all()
        for row in rows:
            writer.writerow([row.id, csv_cell(row.post_type), row.author_profile_id, csv_cell(row.author_profile_type),
                csv_cell(row.author_name), csv_cell(row.subject), csv_cell(row.level), csv_cell(row.status), csv_cell(row.created_at)])
        exported_rows = len(rows)
    elif kind == "tasks":
        writer.writerow(["record_type", "task_id", "owner_account_id", "student_account_id", "title", "category", "group", "due_date", "completed", "created_at"])
        remaining = limit
        if scope in {"all", "personal"} and remaining:
            statement = select(PersonalLearningTask)
            if status_filter in {"open", "completed"}:
                statement = statement.where(PersonalLearningTask.completed == (status_filter == "completed"))
            if owner_account_id:
                statement = statement.where(PersonalLearningTask.owner_account_id == owner_account_id)
            if q.strip():
                needle = "%" + q.strip().replace("%", "\\%").replace("_", "\\_") + "%"
                statement = statement.where(or_(PersonalLearningTask.title.ilike(needle),
                    PersonalLearningTask.category.ilike(needle),
                    cast(PersonalLearningTask.owner_account_id, String).ilike(needle)))
            if start_value:
                statement = statement.where(PersonalLearningTask.created_at >= start_value)
            if end_value:
                statement = statement.where(PersonalLearningTask.created_at < end_value)
            personal = db.scalars(statement.order_by(PersonalLearningTask.id.desc()).limit(remaining)).all()
            for row in personal:
                writer.writerow(["personal", row.id, row.owner_account_id, "", csv_cell(row.title),
                    csv_cell(row.category), "", row.due_date.isoformat() if row.due_date else "",
                    row.completed, csv_cell(row.created_at)])
            exported_rows += len(personal)
            remaining -= len(personal)
        if scope in {"all", "group"} and remaining:
            statement = select(GroupTaskAssignment, GroupLearningTask, LearningGroup, UserAccount).join(
                GroupLearningTask, GroupTaskAssignment.task_id == GroupLearningTask.id
            ).join(LearningGroup, LearningGroup.id == GroupLearningTask.group_id).join(
                UserAccount, UserAccount.id == GroupTaskAssignment.student_account_id
            )
            if status_filter in {"open", "completed"}:
                statement = statement.where(GroupTaskAssignment.completed == (status_filter == "completed"))
            if owner_account_id:
                statement = statement.where(GroupLearningTask.created_by_account_id == owner_account_id)
            if q.strip():
                needle = "%" + q.strip().replace("%", "\\%").replace("_", "\\_") + "%"
                statement = statement.where(or_(GroupLearningTask.title.ilike(needle),
                    LearningGroup.name.ilike(needle), UserAccount.email.ilike(needle)))
            if start_value:
                statement = statement.where(GroupLearningTask.created_at >= start_value)
            if end_value:
                statement = statement.where(GroupLearningTask.created_at < end_value)
            assignments = db.execute(statement.order_by(GroupTaskAssignment.id.desc()).limit(remaining)).all()
            for assignment, task, group, student in assignments:
                writer.writerow(["group_assignment", task.id, task.created_by_account_id, student.id,
                    csv_cell(task.title), "", csv_cell(group.name),
                    task.due_date.isoformat() if task.due_date else "", assignment.completed,
                    csv_cell(assignment.assigned_at)])
            exported_rows += len(assignments)
    else:
        writer.writerow(["event_id", "event_type", "account_id", "target", "ip_address", "created_at", "details"])
        statement = select(SecurityEvent)
        if status_filter:
            statement = statement.where(SecurityEvent.event_type == status_filter)
        if account_id:
            statement = statement.where(SecurityEvent.account_id == account_id)
        if q.strip():
            needle = "%" + q.strip().replace("%", "\\%").replace("_", "\\_") + "%"
            statement = statement.where(or_(SecurityEvent.event_type.ilike(needle),
                SecurityEvent.attempted_email.ilike(needle), SecurityEvent.details.ilike(needle),
                SecurityEvent.ip_address.ilike(needle), cast(SecurityEvent.account_id, String).ilike(needle)))
        if start_value:
            statement = statement.where(SecurityEvent.created_at >= start_value)
        if end_value:
            statement = statement.where(SecurityEvent.created_at < end_value)
        rows = db.scalars(statement.order_by(SecurityEvent.id.desc()).limit(limit)).all()
        for row in rows:
            writer.writerow([row.id, csv_cell(row.event_type), row.account_id,
                csv_cell(row.attempted_email), csv_cell(row.ip_address),
                csv_cell(row.created_at), csv_cell(row.details)])
        exported_rows = len(rows)
    _audit(db, request, actor, "data_exported", kind,
           f"rows={exported_rows}; limit={limit}; role={role or ''}; status={status_filter or ''}; account={account_id or ''}; scope={scope}; owner={owner_account_id or ''}; from={start_value or ''}; to={created_to.isoformat() if created_to else ''}; query={q[:120]}")
    output.seek(0)
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="tutorinn-{kind}.csv"',
                 "Cache-Control": "no-store", "X-Exported-Rows": str(exported_rows),
                 "X-Export-Max-Rows": str(limit),
                 "X-Export-Limit-Reached": "true" if exported_rows >= limit else "false"})
