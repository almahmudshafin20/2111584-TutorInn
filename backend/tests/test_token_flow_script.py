"""Run scripts/check_token_flow.py against a real HTTP server, so the documented flow is proven end to end."""
import os, socket, sys, threading, time, uuid
from pathlib import Path
os.environ.setdefault("DATABASE_URL", f"sqlite:///{Path(__file__).with_name('token-flow-script-test.db')}")
os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-with-at-least-thirty-two-characters")
os.environ.setdefault("PASSWORD_PEPPER", "test-only-password-pepper-with-at-least-32-characters")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import uvicorn
from fastapi.testclient import TestClient

from app import main
from app.auth import timestamp
from app.database import SessionLocal, initialize_database
from app.models import SecurityEvent, UserAccount
import check_token_flow

PASSWORD = "correct-horse-battery-staple-42"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_token_flow_script_passes_against_a_live_server(monkeypatch):
    initialize_database()
    email = f"token-flow-{uuid.uuid4().hex[:10]}@example.com"
    registered = TestClient(main.app).post("/api/auth/register/student", json={
        "full_name": "Token Flow Student", "email": email, "password": PASSWORD,
        "education_level": "University", "subjects": ["Mathematics"],
    })
    assert registered.status_code == 201, registered.text
    with SessionLocal() as db:
        db.query(SecurityEvent).filter(SecurityEvent.event_type.like("auth_attempt_%")).delete(synchronize_session=False)
        account = db.query(UserAccount).filter_by(email=email).one()
        account.email_verified_at = timestamp()
        db.commit()

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.time() + 15
        while not server.started and time.time() < deadline:
            time.sleep(0.05)
        assert server.started, "test server did not start"
        monkeypatch.setenv("TUTORINN_PASSWORD", PASSWORD)
        monkeypatch.setattr(sys, "argv", ["check_token_flow.py", "--base-url", f"http://127.0.0.1:{port}", "--email", email])
        assert check_token_flow.main() == 0
    finally:
        server.should_exit = True
        thread.join(timeout=10)
