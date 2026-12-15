"""The assessment cleanup removes only E2E-AUDIT groups and their rows, and is a dry run by default."""
import os, sys
from datetime import date
from pathlib import Path
os.environ.setdefault("DATABASE_URL", f"sqlite:///{Path(__file__).with_name('remove-test-group-test.db')}")
os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-with-at-least-thirty-two-characters")
os.environ.setdefault("PASSWORD_PEPPER", "test-only-password-pepper-with-at-least-32-characters")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from app.auth import timestamp
from app.database import SessionLocal, initialize_database
from app.models import GroupLearningTask, GroupTaskAssignment, LearningGroup, LearningGroupMember
import remove_assessment_test_group as cleanup


def _group(db, name: str) -> int:
    now = timestamp()
    group = LearningGroup(name=name, description="", created_at=now, updated_at=now)
    db.add(group); db.flush()
    db.add(LearningGroupMember(group_id=group.id, joined_at=now))
    task = GroupLearningTask(group_id=group.id, title="Task", description="", due_date=date(2026, 12, 31),
                             created_at=now, updated_at=now)
    db.add(task); db.flush()
    db.add(GroupTaskAssignment(task_id=task.id, assigned_at=now))
    db.commit()
    return group.id


def test_cleanup_is_a_dry_run_by_default_and_then_removes_only_assessment_groups():
    initialize_database()
    with SessionLocal() as db:
        cleanup.remove_test_groups(db, apply=True)  # start from a clean slate
        keep_id = _group(db, "Demo Shared Group (cleanup test)")
        test_id = _group(db, "E2E-AUDIT name x x cleanup-test")

    with SessionLocal() as db:
        preview = cleanup.remove_test_groups(db, apply=False)
    assert [item["id"] for item in preview] == [test_id]
    assert preview[0]["members"] == 1 and preview[0]["tasks"] == 1
    with SessionLocal() as db:
        assert db.get(LearningGroup, test_id) is not None  # dry run changed nothing

    with SessionLocal() as db:
        removed = cleanup.remove_test_groups(db, apply=True)
    assert [item["id"] for item in removed] == [test_id]
    with SessionLocal() as db:
        assert db.get(LearningGroup, test_id) is None
        assert db.query(LearningGroupMember).filter_by(group_id=test_id).count() == 0
        assert db.query(GroupLearningTask).filter_by(group_id=test_id).count() == 0
        kept_task_ids = [t.id for t in db.query(GroupLearningTask).filter_by(group_id=keep_id)]
        assert db.get(LearningGroup, keep_id) is not None
        assert db.query(LearningGroupMember).filter_by(group_id=keep_id).count() == 1
        assert len(kept_task_ids) == 1
        assert db.query(GroupTaskAssignment).filter(GroupTaskAssignment.task_id.in_(kept_task_ids)).count() == 1
        assert cleanup.remove_test_groups(db, apply=False) == []
