"""Admin moderation of personal tasks, groups and group tasks."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session

from ...core.rbac import require_admin_permission
from ...database import get_db
from ...models import GroupLearningTask, GroupTaskAssignment, LearningGroup, LearningGroupMember, PersonalLearningTask, UserAccount
from .common import _audit
from ...services.admin_queries import filter_created_range

router = APIRouter(tags=["Admin"])


@router.get("/api/admin/tasks")
def admin_tasks(
    q: str = Query(default="", max_length=120),
    status_filter: str | None = Query(default=None, alias="status", pattern="^(open|completed)$"),
    owner_account_id: int | None = Query(default=None, ge=1),
    created_from: date | None = Query(default=None),
    created_to: date | None = Query(default=None),
    offset: int = Query(default=0, ge=0, le=100000), limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db), _: UserAccount = Depends(require_admin_permission("view_tasks")),
) -> dict:
    statement = select(PersonalLearningTask)
    if status_filter:
        statement = statement.where(PersonalLearningTask.completed == (status_filter == "completed"))
    if owner_account_id:
        statement = statement.where(PersonalLearningTask.owner_account_id == owner_account_id)
    if q.strip():
        needle = "%" + q.strip().replace("%", "\\%").replace("_", "\\_") + "%"
        statement = statement.where(or_(PersonalLearningTask.title.ilike(needle),
            PersonalLearningTask.category.ilike(needle),
            cast(PersonalLearningTask.owner_account_id, String).ilike(needle)))
    if created_from and created_to and created_from > created_to:
        raise HTTPException(status_code=422, detail="The start date must not be after the end date.")
    statement = filter_created_range(statement, PersonalLearningTask.created_at, created_from, created_to)
    total = int(db.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    rows = db.scalars(statement.order_by(PersonalLearningTask.created_at.desc(), PersonalLearningTask.id.desc()).offset(offset).limit(limit)).all()
    return {"items": [{"id": row.id, "owner_account_id": row.owner_account_id, "title": row.title,
        "category": row.category, "due_date": row.due_date.isoformat() if row.due_date else None,
        "completed": row.completed, "created_at": row.created_at} for row in rows],
        "total": total, "offset": offset, "limit": limit}


@router.delete("/api/admin/group-tasks/bulk")
def bulk_delete_group_tasks(payload: dict, request: Request, db: Session = Depends(get_db),
                            actor: UserAccount = Depends(require_admin_permission("delete_tasks"))) -> dict:
    ids = payload.get("task_ids")
    reason = str(payload.get("reason", "")).strip()
    if payload.get("confirm") is not True:
        raise HTTPException(status_code=422, detail="Explicit confirmation is required before deleting group tasks.")
    if not isinstance(ids, list) or not ids or len(ids) > 50 or any(type(i) is not int for i in ids) or len(ids) != len(set(ids)):
        raise HTTPException(status_code=422, detail="Select between 1 and 50 unique group task IDs.")
    if len(reason) < 5 or len(reason) > 500:
        raise HTTPException(status_code=422, detail="Provide a deletion reason between 5 and 500 characters.")
    results = []
    for task_id in ids:
        task = db.get(GroupLearningTask, task_id)
        if task is None:
            results.append({"task_id": task_id, "success": False, "error": "Group task not found."})
            continue
        group_name = db.scalar(select(LearningGroup.name).where(LearningGroup.id == task.group_id)) or "unknown"
        assignment_count = int(db.scalar(select(func.count()).select_from(GroupTaskAssignment).where(
            GroupTaskAssignment.task_id == task_id
        )) or 0)
        db.query(GroupTaskAssignment).filter(GroupTaskAssignment.task_id == task_id).delete(synchronize_session=False)
        db.delete(task)
        results.append({"task_id": task_id, "success": True, "group_name": group_name,
                        "assignments_removed": assignment_count})
    db.commit()
    for result in results:
        if result["success"]:
            _audit(db, request, actor, "group_task_deleted", str(result["task_id"]),
                   f"group={result['group_name']}; assignments={result['assignments_removed']}; reason={reason}")
    return {"results": results, "succeeded": sum(item["success"] for item in results),
            "failed": sum(not item["success"] for item in results)}


@router.delete("/api/admin/group-tasks/{task_id}")
def delete_group_task(task_id: int, payload: dict, request: Request, db: Session = Depends(get_db),
                      actor: UserAccount = Depends(require_admin_permission("delete_tasks"))) -> dict:
    """Single-item moderation delete; reuses the audited bulk path with one ID."""
    result = bulk_delete_group_tasks({**payload, "task_ids": [task_id]}, request, db, actor)
    if not result["succeeded"]:
        raise HTTPException(status_code=404, detail="Group task not found.")
    return {"deleted": True, "task_id": task_id}


@router.get("/api/admin/groups")
def admin_groups(
    q: str = Query(default="", max_length=120),
    owner_account_id: int | None = Query(default=None, ge=1),
    created_from: date | None = Query(default=None),
    created_to: date | None = Query(default=None),
    offset: int = Query(default=0, ge=0, le=100000), limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db), _: UserAccount = Depends(require_admin_permission("view_groups")),
) -> dict:
    statement = select(LearningGroup, UserAccount).join(UserAccount, UserAccount.id == LearningGroup.owner_account_id)
    if owner_account_id:
        statement = statement.where(LearningGroup.owner_account_id == owner_account_id)
    if q.strip():
        needle = "%" + q.strip().replace("%", "\\%").replace("_", "\\_") + "%"
        statement = statement.where(or_(LearningGroup.name.ilike(needle), UserAccount.email.ilike(needle),
            cast(LearningGroup.owner_account_id, String).ilike(needle)))
    if created_from and created_to and created_from > created_to:
        raise HTTPException(status_code=422, detail="The start date must not be after the end date.")
    statement = filter_created_range(statement, LearningGroup.created_at, created_from, created_to)
    total = int(db.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    rows = db.execute(statement.order_by(LearningGroup.created_at.desc(), LearningGroup.id.desc()).offset(offset).limit(limit)).all()
    result = []
    for group, owner in rows:
        members = int(db.scalar(select(func.count()).select_from(LearningGroupMember).where(LearningGroupMember.group_id == group.id)) or 0)
        tasks = int(db.scalar(select(func.count()).select_from(GroupLearningTask).where(GroupLearningTask.group_id == group.id)) or 0)
        assignments = int(db.scalar(select(func.count()).select_from(GroupTaskAssignment).join(
            GroupLearningTask, GroupTaskAssignment.task_id == GroupLearningTask.id
        ).where(GroupLearningTask.group_id == group.id)) or 0)
        result.append({"id": group.id, "name": group.name, "owner_account_id": group.owner_account_id,
            "owner_email": owner.email, "member_count": members, "task_count": tasks,
            "assignment_count": assignments, "created_at": group.created_at, "status": "active"})
    return {"items": result, "total": total, "offset": offset, "limit": limit}


@router.get("/api/admin/group-tasks")
def admin_group_tasks(
    q: str = Query(default="", max_length=120),
    owner_account_id: int | None = Query(default=None, ge=1),
    created_from: date | None = Query(default=None),
    created_to: date | None = Query(default=None),
    offset: int = Query(default=0, ge=0, le=100000), limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db), _: UserAccount = Depends(require_admin_permission("view_tasks")),
) -> dict:
    statement = select(GroupLearningTask, LearningGroup, UserAccount).join(
        LearningGroup, LearningGroup.id == GroupLearningTask.group_id
    ).join(UserAccount, UserAccount.id == GroupLearningTask.created_by_account_id)
    if owner_account_id:
        statement = statement.where(GroupLearningTask.created_by_account_id == owner_account_id)
    if q.strip():
        needle = "%" + q.strip().replace("%", "\\%").replace("_", "\\_") + "%"
        statement = statement.where(or_(GroupLearningTask.title.ilike(needle),
            LearningGroup.name.ilike(needle), UserAccount.email.ilike(needle),
            cast(GroupLearningTask.id, String).ilike(needle)))
    if created_from and created_to and created_from > created_to:
        raise HTTPException(status_code=422, detail="The start date must not be after the end date.")
    statement = filter_created_range(statement, GroupLearningTask.created_at, created_from, created_to)
    total = int(db.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    rows = db.execute(statement.order_by(GroupLearningTask.created_at.desc(), GroupLearningTask.id.desc())
                      .offset(offset).limit(limit)).all()
    items = []
    for task, group, creator in rows:
        assignments = db.execute(select(GroupTaskAssignment, UserAccount).join(
            UserAccount, UserAccount.id == GroupTaskAssignment.student_account_id
        ).where(GroupTaskAssignment.task_id == task.id).order_by(UserAccount.email)).all()
        completed = sum(1 for assignment, _account in assignments if assignment.completed)
        status_value = ("Unassigned" if not assignments else
                        "Completed" if completed == len(assignments) else
                        "In progress" if completed else "Assigned")
        items.append({
            "id": task.id, "title": task.title, "group_id": group.id, "group_name": group.name,
            "created_by_email": creator.email,
            "assigned_students": [{"account_id": account.id, "email": account.email,
                                   "completed": assignment.completed}
                                  for assignment, account in assignments],
            "assignment_count": len(assignments), "completed_count": completed,
            "status": status_value, "due_date": task.due_date.isoformat() if task.due_date else None,
            "created_at": task.created_at,
        })
    return {"items": items, "total": total, "offset": offset, "limit": limit}


@router.delete("/api/admin/tasks/bulk")
def bulk_delete_personal_tasks(payload: dict, request: Request, db: Session = Depends(get_db),
                               actor: UserAccount = Depends(require_admin_permission("delete_tasks"))) -> dict:
    ids = payload.get("task_ids")
    reason = str(payload.get("reason", "")).strip()
    if payload.get("confirm") is not True:
        raise HTTPException(status_code=422, detail="Explicit confirmation is required before deleting tasks.")
    if not isinstance(ids, list) or not ids or len(ids) > 50 or any(type(i) is not int for i in ids) or len(ids) != len(set(ids)):
        raise HTTPException(status_code=422, detail="Select between 1 and 50 unique task IDs.")
    if len(reason) < 5 or len(reason) > 500:
        raise HTTPException(status_code=422, detail="Provide a deletion reason between 5 and 500 characters.")
    results = []
    for task_id in ids:
        task = db.get(PersonalLearningTask, task_id)
        if task is None:
            results.append({"task_id": task_id, "success": False, "error": "Task not found."})
        else:
            db.delete(task)
            results.append({"task_id": task_id, "success": True})
    db.commit()
    for result in results:
        if result["success"]:
            _audit(db, request, actor, "personal_task_deleted", str(result["task_id"]), reason)
    return {"results": results, "succeeded": sum(item["success"] for item in results),
            "failed": sum(not item["success"] for item in results)}


@router.delete("/api/admin/tasks/{task_id}")
def delete_personal_task(task_id: int, payload: dict, request: Request, db: Session = Depends(get_db),
                         actor: UserAccount = Depends(require_admin_permission("delete_tasks"))) -> dict:
    """Single-item moderation delete; reuses the audited bulk path with one ID."""
    result = bulk_delete_personal_tasks({**payload, "task_ids": [task_id]}, request, db, actor)
    if not result["succeeded"]:
        raise HTTPException(status_code=404, detail="Task not found.")
    return {"deleted": True, "task_id": task_id}


@router.delete("/api/admin/groups/bulk")
def bulk_delete_learning_groups(payload: dict, request: Request, db: Session = Depends(get_db),
                                actor: UserAccount = Depends(require_admin_permission("delete_groups"))) -> dict:
    ids = payload.get("group_ids")
    reason = str(payload.get("reason", "")).strip()
    if payload.get("confirm") is not True:
        raise HTTPException(status_code=422, detail="Explicit confirmation is required before deleting groups.")
    if not isinstance(ids, list) or not ids or len(ids) > 50 or any(type(i) is not int for i in ids) or len(ids) != len(set(ids)):
        raise HTTPException(status_code=422, detail="Select between 1 and 50 unique group IDs.")
    if len(reason) < 5 or len(reason) > 500:
        raise HTTPException(status_code=422, detail="Provide a deletion reason between 5 and 500 characters.")
    results = []
    for group_id in ids:
        try:
            outcome = admin_delete_group(group_id, {"confirm": True, "reason": reason}, request, db, actor)
            results.append({"group_id": group_id, "success": True, "members_removed": outcome["members_removed"],
                            "tasks_removed": outcome["tasks_removed"]})
        except HTTPException as exc:
            db.rollback()
            results.append({"group_id": group_id, "success": False, "error": exc.detail})
    return {"results": results, "succeeded": sum(item["success"] for item in results),
            "failed": sum(not item["success"] for item in results)}


@router.delete("/api/admin/groups/{group_id}")
def admin_delete_group(group_id: int, payload: dict, request: Request, db: Session = Depends(get_db),
                       actor: UserAccount = Depends(require_admin_permission("delete_groups"))) -> dict:
    if payload.get("confirm") is not True or len(str(payload.get("reason", "")).strip()) < 5:
        raise HTTPException(status_code=422, detail="Explicit confirmation and a deletion reason are required.")
    group = db.get(LearningGroup, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="Learning group not found.")
    task_ids = list(db.scalars(select(GroupLearningTask.id).where(GroupLearningTask.group_id == group_id)).all())
    member_count = int(db.scalar(select(func.count()).select_from(LearningGroupMember).where(LearningGroupMember.group_id == group_id)) or 0)
    assignment_count = int(db.scalar(select(func.count()).select_from(GroupTaskAssignment).join(
        GroupLearningTask, GroupTaskAssignment.task_id == GroupLearningTask.id
    ).where(GroupLearningTask.group_id == group_id)) or 0)
    for task_id in task_ids:
        db.query(GroupTaskAssignment).filter(GroupTaskAssignment.task_id == task_id).delete(synchronize_session=False)
    db.query(GroupLearningTask).filter(GroupLearningTask.group_id == group_id).delete(synchronize_session=False)
    db.query(LearningGroupMember).filter(LearningGroupMember.group_id == group_id).delete(synchronize_session=False)
    db.delete(group)
    db.commit()
    _audit(db, request, actor, "learning_group_deleted", str(group_id),
           f"name={group.name}; members={member_count}; tasks={len(task_ids)}; assignments={assignment_count}; reason={str(payload.get('reason', '')).strip()}")
    return {"deleted": True, "group_id": group_id, "members_removed": member_count,
            "tasks_removed": len(task_ids), "assignments_removed": assignment_count}
