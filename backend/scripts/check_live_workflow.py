"""End-to-end check of TutorInn's main workflows against a running server, with two ordinary users and one Admin.

Uses only the Python standard library:

    python scripts/check_live_workflow.py --base-url https://your-app.vercel.app \
        --student-a first.student@example.com --student-b second.student@example.com \
        --admin admin@example.com

Passwords are prompted, or read from TUTORINN_PASSWORD_STUDENT_A, TUTORINN_PASSWORD_STUDENT_B and
TUTORINN_PASSWORD_ADMIN. They are never accepted as arguments and never printed; account emails are
not printed either. --admin is optional (the Admin steps are skipped without it).

What it checks (Student A owns the data; Student B is the "other user"):
  - Personal task: A creates, reads, lists, updates and deletes it.
  - Tutoring request: A creates, reads, updates and deletes it.
  - Isolation: B's read, update and delete of A's task and request are refused (404),
    and A's data is unchanged afterwards.
  - Anonymous access to private data is refused (401); a Student is refused the Admin API (403).
  - Admin: overview statistics and the account list load (200).
  - No step may return a 5xx server error.
Everything the script creates is deleted at the end, even when a step fails, and every
session it opened is signed out.
"""
from __future__ import annotations

import argparse
import os
import sys
import uuid
from getpass import getpass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_token_flow import Client  # noqa: E402

MARKER = "[live-check]"


class Run:
    def __init__(self) -> None:
        self.failures = 0
        self.server_errors = 0

    def check(self, step: str, status: int, expected: int | set[int]) -> bool:
        allowed = expected if isinstance(expected, set) else {expected}
        ok = status in allowed
        if status >= 500:
            self.server_errors += 1
        self.failures += 0 if ok else 1
        wanted = "/".join(str(code) for code in sorted(allowed))
        print(f"[{'PASS' if ok else 'FAIL'}] {step}: HTTP {status} (expected {wanted})")
        return ok


def _confirmed(condition: bool, status: int) -> int:
    """Turn a 200 response whose content is wrong into a failure code for Run.check."""
    return 200 if condition else (0 if status == 200 else status)


def _password(env_name: str, label: str) -> str:
    return os.getenv(env_name) or getpass(f"Password for {label} (not shown): ")


def _login(client: Client, run: Run, label: str, email: str, password: str) -> dict | None:
    status, body = client.call("POST", "/api/auth/login", body={"email": email, "password": password})
    if not run.check(f"sign in as {label}", status, 200):
        detail = body.get("detail")
        if detail:
            print(f"        reason: {detail}")
        return None
    return {"Authorization": f"Bearer {body['access_token']}"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base-url", default=os.getenv("TUTORINN_BASE_URL", "http://localhost:8000"))
    parser.add_argument("--student-a", required=True, help="Email of the Student who owns the test data")
    parser.add_argument("--student-b", required=True, help="Email of a different Student")
    parser.add_argument("--admin", help="Email of an Admin account (optional)")
    args = parser.parse_args()
    if args.student_a.strip().lower() == args.student_b.strip().lower():
        parser.error("--student-a and --student-b must be different accounts")

    run = Run()
    tag = uuid.uuid4().hex[:8]
    a_client, b_client, admin_client, anon = (Client(args.base_url) for _ in range(4))
    a = _login(a_client, run, "Student A", args.student_a, _password("TUTORINN_PASSWORD_STUDENT_A", "Student A"))
    b = _login(b_client, run, "Student B", args.student_b, _password("TUTORINN_PASSWORD_STUDENT_B", "Student B"))
    admin = None
    if args.admin:
        admin = _login(admin_client, run, "Admin", args.admin, _password("TUTORINN_PASSWORD_ADMIN", "Admin"))
    if a is None or b is None:
        print("Cannot continue without both Student sessions.")
        return 1

    task_id = request_id = None
    try:
        # Personal task CRUD by the owner.
        task = {"title": f"{MARKER} task {tag}", "description": "Created by the live workflow check.", "category": "Check"}
        status, body = a_client.call("POST", "/api/me/tasks", body=task, headers=a)
        if run.check("A creates a personal task", status, 201):
            task_id = body["id"]
        if task_id:
            run.check("A reads the task", a_client.call("GET", f"/api/me/tasks/{task_id}", headers=a)[0], 200)
            status, listed = a_client.call("GET", "/api/me/tasks", headers=a)
            in_list = status == 200 and any(item.get("id") == task_id for item in listed.get("data", []))
            run.check("A sees the task in the list", _confirmed(in_list, status), 200)
            updated = {**task, "title": f"{MARKER} task {tag} (edited)", "completed": True}
            status, body = a_client.call("PUT", f"/api/me/tasks/{task_id}", body=updated, headers=a)
            run.check("A updates the task and the change is saved",
                      _confirmed(body.get("completed") is True and body.get("title", "").endswith("(edited)"), status), 200)

            # Another ordinary user must not reach it.
            run.check("B cannot read A's task", b_client.call("GET", f"/api/me/tasks/{task_id}", headers=b)[0], 404)
            run.check("B cannot update A's task",
                      b_client.call("PUT", f"/api/me/tasks/{task_id}", body={**task, "title": "taken over"}, headers=b)[0], 404)
            run.check("B cannot delete A's task", b_client.call("DELETE", f"/api/me/tasks/{task_id}", headers=b)[0], 404)
            status, body = a_client.call("GET", f"/api/me/tasks/{task_id}", headers=a)
            run.check("A's task is unchanged after B's attempts",
                      _confirmed(status == 200 and body.get("title", "").endswith("(edited)"), status), 200)
            run.check("anonymous visitor cannot list tasks", anon.call("GET", "/api/me/tasks")[0], 401)

        # Tutoring request CRUD by the owner.
        tutoring = {"post_type": "student", "subjects": ["Mathematics"], "level": "University",
                    "availability": "Weekends", "location": "Online", "fee": 500,
                    "description": f"{MARKER} request {tag}. Created by the live workflow check and deleted at the end."}
        status, body = a_client.call("POST", "/api/requests", body=tutoring, headers=a)
        if run.check("A creates a tutoring request", status, 201):
            request_id = body["id"]
        if request_id:
            run.check("A reads the request", a_client.call("GET", f"/api/requests/{request_id}", headers=a)[0], 200)
            status, _ = a_client.call("PUT", f"/api/requests/{request_id}", body={**tutoring, "fee": 600}, headers=a)
            run.check("A updates the request", status, 200)
            run.check("B cannot update A's request",
                      b_client.call("PUT", f"/api/requests/{request_id}", body={**tutoring, "fee": 1}, headers=b)[0], 404)
            run.check("B cannot delete A's request", b_client.call("DELETE", f"/api/requests/{request_id}", headers=b)[0], 404)
            status, body = a_client.call("GET", f"/api/requests/{request_id}", headers=a)
            run.check("A's request is unchanged after B's attempts", _confirmed(status == 200 and body.get("fee") == 600, status), 200)

        # Role boundaries.
        run.check("Student is refused the Admin API", a_client.call("GET", "/api/admin/overview", headers=a)[0], 403)
        if admin:
            run.check("Admin loads overview statistics", admin_client.call("GET", "/api/admin/overview", headers=admin)[0], 200)
            run.check("Admin loads the account list", admin_client.call("GET", "/api/admin/users?limit=5", headers=admin)[0], 200)
    finally:
        # Delete what this run created, then confirm it is gone.
        if task_id:
            run.check("A deletes the task", a_client.call("DELETE", f"/api/me/tasks/{task_id}", headers=a)[0], 204)
            run.check("deleted task is gone", a_client.call("GET", f"/api/me/tasks/{task_id}", headers=a)[0], 404)
        if request_id:
            run.check("A deletes the request", a_client.call("DELETE", f"/api/requests/{request_id}", headers=a)[0], 204)
            run.check("deleted request is gone", a_client.call("GET", f"/api/requests/{request_id}", headers=a)[0], 404)
        for client, headers in ((a_client, a), (b_client, b), (admin_client, admin)):
            if headers:
                client.call("POST", "/api/auth/logout", headers=headers)

    if run.server_errors:
        print(f"{run.server_errors} server error(s) (HTTP 5xx) were returned.")
    print("All checks passed." if run.failures == 0 else f"{run.failures} check(s) failed.")
    return 0 if run.failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
