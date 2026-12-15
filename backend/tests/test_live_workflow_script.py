"""Run scripts/check_live_workflow.py against a real HTTP server with two Students and one Admin."""
import os, socket, sys, threading, time, uuid
from pathlib import Path
os.environ.setdefault("DATABASE_URL", f"sqlite:///{Path(__file__).with_name('live-workflow-script-test.db')}")
os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-with-at-least-thirty-two-characters")
os.environ.setdefault("PASSWORD_PEPPER", "test-only-password-pepper-with-at-least-32-characters")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import uvicorn
from fastapi.testclient import TestClient

from app import main
from app.auth import hash_password, timestamp
from app.database import SessionLocal, initialize_database
from app.models import LearningPost, PersonalLearningTask, SecurityEvent, UserAccount
import check_live_workflow

PASSWORD = "correct-horse-battery-staple-42"


def _student(api: TestClient) -> str:
    email = f"live-check-{uuid.uuid4().hex[:10]}@example.com"
    registered = api.post("/api/auth/register/student", json={
        "full_name": "Live Check Student", "email": email, "password": PASSWORD,
        "education_level": "University", "subjects": ["Mathematics"],
    })
    assert registered.status_code == 201, registered.text
    api.cookies.clear()
    return email


def test_live_workflow_script_passes_and_cleans_up(monkeypatch):
    initialize_database()
    api = TestClient(main.app)
    student_a, student_b = _student(api), _student(api)
    admin_email = f"live-check-admin-{uuid.uuid4().hex[:10]}@example.com"
    with SessionLocal() as db:
        db.query(SecurityEvent).filter(SecurityEvent.event_type.like("auth_attempt_%")).delete(synchronize_session=False)
        for email in (student_a, student_b):
            db.query(UserAccount).filter_by(email=email).one().email_verified_at = timestamp()
        db.add(UserAccount(email=admin_email, password_hash=hash_password(PASSWORD), role="admin", status="active",
                           created_at=timestamp(), updated_at=timestamp(), email_verified_at=timestamp()))
        db.commit()
        owner_id = db.query(UserAccount).filter_by(email=student_a).one().id
        tasks_before = db.query(PersonalLearningTask).filter_by(owner_account_id=owner_id).count()
        posts_before = db.query(LearningPost).filter(LearningPost.description.like("[live-check]%")).count()

    sock = socket.socket(); sock.bind(("127.0.0.1", 0)); port = sock.getsockname()[1]; sock.close()
    server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.time() + 15
        while not server.started and time.time() < deadline:
            time.sleep(0.05)
        assert server.started, "test server did not start"
        for name in ("STUDENT_A", "STUDENT_B", "ADMIN"):
            monkeypatch.setenv(f"TUTORINN_PASSWORD_{name}", PASSWORD)
        monkeypatch.setattr(sys, "argv", ["check_live_workflow.py", "--base-url", f"http://127.0.0.1:{port}",
                                          "--student-a", student_a, "--student-b", student_b, "--admin", admin_email])
        assert check_live_workflow.main() == 0
    finally:
        server.should_exit = True
        thread.join(timeout=10)

    with SessionLocal() as db:
        assert db.query(PersonalLearningTask).filter_by(owner_account_id=owner_id).count() == tasks_before
        assert db.query(LearningPost).filter(LearningPost.description.like("[live-check]%")).count() == posts_before
