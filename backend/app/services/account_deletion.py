"""Business rules for removing a deleted account's content."""

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..core.security import timestamp
from ..models import AccountDeletionRequest, ContentReport, GroupLearningTask, GroupTaskAssignment, InterestResponse, LearningGroup, LearningGroupMember, LearningPost, PersonalLearningTask, RefreshSession, RetainedContent, SecurityEvent, Student, Tutor, TutorVerification, UserAccount


def owned_deletion_content(db: Session, account: UserAccount) -> dict[str, set[int]]:
    """Return content records owned by an account, keyed by stable content type."""
    student = db.scalar(select(Student).where(Student.account_id == account.id))
    tutor = db.scalar(select(Tutor).where(Tutor.account_id == account.id))
    profile_id = student.id if student else (tutor.id if tutor else None)
    profile_type = "student" if student else ("tutor" if tutor else None)
    posts = set(db.scalars(select(LearningPost.id).where(
        LearningPost.author_profile_id == profile_id,
        LearningPost.author_profile_type == profile_type,
    )).all()) if profile_id is not None else set()
    groups = set(db.scalars(select(LearningGroup.id).where(
        LearningGroup.owner_account_id == account.id,
    )).all())
    tasks = select(GroupLearningTask.id).where(or_(
        GroupLearningTask.created_by_account_id == account.id,
        GroupLearningTask.group_id.in_(groups) if groups else False,
    ))
    return {
        "learning_post": posts,
        "personal_task": set(db.scalars(select(PersonalLearningTask.id).where(
            PersonalLearningTask.owner_account_id == account.id,
        )).all()),
        "learning_group": groups,
        "group_task": set(db.scalars(tasks).all()),
        "group_assignment": set(db.scalars(select(GroupTaskAssignment.id).where(
            GroupTaskAssignment.student_account_id == account.id,
        )).all()),
    }


def selection_map(items: list[dict]) -> dict[str, set[int]]:
    selected = {kind: set() for kind in (
        "learning_post", "personal_task", "learning_group", "group_task", "group_assignment",
    )}
    raw_keys = [(item["content_type"], item["content_id"]) for item in items]
    if len(raw_keys) != len(set(raw_keys)):
        raise HTTPException(status_code=422, detail="A content item can only be selected once.")
    for item in items:
        kind, content_id = item["content_type"], item["content_id"]
        if kind not in selected or content_id <= 0:
            raise HTTPException(status_code=422, detail="The selected content list is invalid.")
        selected[kind].add(content_id)
    return selected


def delete_selected_content(
    db: Session,
    account: UserAccount,
    deletion: AccountDeletionRequest,
    content_action: str,
    selected_items: list[dict],
    visibility: str,
    anonymize_content: bool,
) -> dict[str, int]:
    """Delete selected owned items and detach retained items before account removal."""
    owned = owned_deletion_content(db, account)
    selected = selection_map(selected_items)
    for kind, ids in selected.items():
        if not ids.issubset(owned[kind]):
            raise HTTPException(status_code=422, detail="One or more selected items are no longer owned by this account.")

    if content_action == "delete_all":
        to_delete = {kind: set(ids) for kind, ids in owned.items()}
    elif content_action == "delete_selected":
        to_delete = {kind: set(ids) for kind, ids in selected.items()}
    else:
        to_delete = {kind: set() for kind in owned}

    groups_to_delete = to_delete["learning_group"]
    if groups_to_delete:
        other_members = int(db.scalar(select(func.count()).select_from(LearningGroupMember).where(
            LearningGroupMember.group_id.in_(groups_to_delete),
            (LearningGroupMember.student_account_id.is_(None)) | (LearningGroupMember.student_account_id != account.id),
        )) or 0)
        other_assignments = int(db.scalar(select(func.count()).select_from(GroupTaskAssignment).join(
            GroupLearningTask, GroupTaskAssignment.task_id == GroupLearningTask.id,
        ).where(
            GroupLearningTask.group_id.in_(groups_to_delete),
            (GroupTaskAssignment.student_account_id.is_(None)) | (GroupTaskAssignment.student_account_id != account.id),
        )) or 0)
        if other_members or other_assignments:
            raise HTTPException(
                status_code=409,
                detail="This group still contains other students or their assignments. Retain the group or transfer its learning data before deleting it.",
            )

    tasks_to_delete = to_delete["group_task"]
    if tasks_to_delete:
        other_assignments = int(db.scalar(select(func.count()).select_from(GroupTaskAssignment).where(
            GroupTaskAssignment.task_id.in_(tasks_to_delete),
            (GroupTaskAssignment.student_account_id.is_(None)) | (GroupTaskAssignment.student_account_id != account.id),
        )) or 0)
        if other_assignments:
            raise HTTPException(
                status_code=409,
                detail="One or more selected group tasks contain other students' assignments. Retain or transfer those tasks before deleting them.",
            )

    if groups_to_delete:
        dependent_tasks = set(db.scalars(select(GroupLearningTask.id).where(
            GroupLearningTask.group_id.in_(groups_to_delete),
        )).all())
        tasks_to_delete.update(dependent_tasks)
    if tasks_to_delete:
        dependent_assignments = set(db.scalars(select(GroupTaskAssignment.id).where(
            GroupTaskAssignment.task_id.in_(tasks_to_delete),
        )).all())
        to_delete["group_assignment"].update(dependent_assignments)

    retained_counts: dict[str, int] = {}
    for kind, ids in owned.items():
        retained_ids = ids - to_delete[kind]
        retained_counts[kind] = len(retained_ids)
        for content_id in retained_ids:
            db.add(RetainedContent(
                deletion_request_id=deletion.id, content_type=kind, content_id=content_id,
                visibility=visibility, anonymized=anonymize_content, created_at=timestamp(),
            ))

    student = db.scalar(select(Student).where(Student.account_id == account.id))
    tutor = db.scalar(select(Tutor).where(Tutor.account_id == account.id))
    profile_id = student.id if student else (tutor.id if tutor else None)
    profile_type = "student" if student else ("tutor" if tutor else None)
    if profile_id is not None:
        retained_posts = owned["learning_post"] - to_delete["learning_post"]
        if retained_posts:
            updates = {"author_profile_id": None, "author_profile_type": None}
            if anonymize_content:
                updates["author_name"] = "Deleted user"
            db.query(LearningPost).filter(LearningPost.id.in_(retained_posts)).update(
                updates, synchronize_session=False,
            )
        db.query(InterestResponse).filter(
            InterestResponse.profile_id == profile_id,
            InterestResponse.profile_type == profile_type,
        ).delete(synchronize_session=False)
        db.query(ContentReport).filter(
            ContentReport.target_type == "profile",
            ContentReport.target_role == account.role,
            ContentReport.target_id == profile_id,
        ).delete(synchronize_session=False)

    deleted_posts = to_delete["learning_post"]
    if deleted_posts:
        db.query(InterestResponse).filter(InterestResponse.post_id.in_(deleted_posts)).delete(synchronize_session=False)
        db.query(ContentReport).filter(
            ContentReport.target_type.in_(["tutoring_post", "tutoring_request"]),
            ContentReport.target_id.in_(deleted_posts),
        ).delete(synchronize_session=False)
        db.query(LearningPost).filter(LearningPost.id.in_(deleted_posts)).delete(synchronize_session=False)

    retained_personal = owned["personal_task"] - to_delete["personal_task"]
    if retained_personal:
        db.query(PersonalLearningTask).filter(PersonalLearningTask.id.in_(retained_personal)).update(
            {"owner_account_id": None}, synchronize_session=False,
        )
    if to_delete["personal_task"]:
        db.query(PersonalLearningTask).filter(PersonalLearningTask.id.in_(to_delete["personal_task"])).delete(synchronize_session=False)

    retained_groups = owned["learning_group"] - groups_to_delete
    if retained_groups:
        db.query(LearningGroup).filter(LearningGroup.id.in_(retained_groups)).update(
            {"owner_account_id": None}, synchronize_session=False,
        )
    if groups_to_delete:
        db.query(LearningGroupMember).filter(LearningGroupMember.group_id.in_(groups_to_delete)).delete(synchronize_session=False)
        db.query(LearningGroup).filter(LearningGroup.id.in_(groups_to_delete)).delete(synchronize_session=False)

    retained_tasks = owned["group_task"] - tasks_to_delete
    if retained_tasks:
        db.query(GroupLearningTask).filter(GroupLearningTask.id.in_(retained_tasks)).update(
            {"created_by_account_id": None}, synchronize_session=False,
        )
    if tasks_to_delete:
        db.query(GroupTaskAssignment).filter(GroupTaskAssignment.task_id.in_(tasks_to_delete)).delete(synchronize_session=False)
        db.query(GroupLearningTask).filter(GroupLearningTask.id.in_(tasks_to_delete)).delete(synchronize_session=False)

    retained_assignments = owned["group_assignment"] - to_delete["group_assignment"]
    if retained_assignments:
        db.query(GroupTaskAssignment).filter(GroupTaskAssignment.id.in_(retained_assignments)).update(
            {"student_account_id": None}, synchronize_session=False,
        )
    if to_delete["group_assignment"]:
        db.query(GroupTaskAssignment).filter(GroupTaskAssignment.id.in_(to_delete["group_assignment"])).delete(synchronize_session=False)

    db.query(LearningGroupMember).filter(
        LearningGroupMember.student_account_id == account.id,
    ).delete(synchronize_session=False)
    db.query(ContentReport).filter(ContentReport.reporter_account_id == account.id).delete(synchronize_session=False)
    if tutor is not None:
        db.query(TutorVerification).filter(TutorVerification.tutor_id == tutor.id).delete(synchronize_session=False)
        db.delete(tutor)
    if student is not None:
        db.delete(student)

    email = account.email
    db.query(RefreshSession).filter(RefreshSession.account_id == account.id).delete(synchronize_session=False)
    db.query(SecurityEvent).filter(
        or_(SecurityEvent.account_id == account.id, SecurityEvent.attempted_email == email),
    ).update(
        {"account_id": None, "attempted_email": "", "details": "deleted_account_id=" + str(account.id)},
        synchronize_session=False,
    )
    deletion.account_id = None
    deletion.account_email = "[deleted]"
    deletion.reason = ""
    db.delete(account)
    db.flush()
    return retained_counts
