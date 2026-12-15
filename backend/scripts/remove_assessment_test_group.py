"""Remove learning groups left behind by the CSE309 assessment's end-to-end test.

Only groups whose name starts with "E2E-AUDIT" are touched. Accounts, the demo group and every
other group are never changed. Runs as a dry run unless --apply is given:

    python scripts/remove_assessment_test_group.py            # list what would be removed
    python scripts/remove_assessment_test_group.py --apply    # remove it

Uses the same database settings as the API (DATABASE_URL, falling back to POSTGRES_URL).
Each group is removed with its assignments, tasks and member rows in one transaction.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, func, select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models import GroupLearningTask, GroupTaskAssignment, LearningGroup, LearningGroupMember  # noqa: E402

TEST_GROUP_PREFIX = "E2E-AUDIT"


def find_test_groups(db) -> list[LearningGroup]:
    return list(db.scalars(select(LearningGroup).where(LearningGroup.name.startswith(TEST_GROUP_PREFIX))
                           .order_by(LearningGroup.id)).all())


def remove_test_groups(db, apply: bool) -> list[dict]:
    """Return a summary of each matching group; delete them when apply is True."""
    summary = []
    for group in find_test_groups(db):
        task_ids = list(db.scalars(select(GroupLearningTask.id).where(GroupLearningTask.group_id == group.id)).all())
        members = db.scalar(select(func.count()).select_from(LearningGroupMember)
                            .where(LearningGroupMember.group_id == group.id)) or 0
        summary.append({"id": group.id, "name": group.name, "members": members, "tasks": len(task_ids)})
        if apply:
            if task_ids:
                db.execute(delete(GroupTaskAssignment).where(GroupTaskAssignment.task_id.in_(task_ids)))
                db.execute(delete(GroupLearningTask).where(GroupLearningTask.id.in_(task_ids)))
            db.execute(delete(LearningGroupMember).where(LearningGroupMember.group_id == group.id))
            db.delete(group)
    if apply:
        db.commit()
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="Delete the groups (default: dry run)")
    args = parser.parse_args()
    with SessionLocal() as db:
        summary = remove_test_groups(db, apply=args.apply)
    if not summary:
        print("No assessment test groups found. Nothing to do.")
        return 0
    for item in summary:
        print(f"{'Removed' if args.apply else 'Would remove'} group {item['id']} \"{item['name']}\" "
              f"({item['members']} member rows, {item['tasks']} tasks)")
    if not args.apply:
        print("Dry run only. Re-run with --apply to remove these groups.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
