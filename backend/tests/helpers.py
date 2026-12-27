import uuid
from pathlib import Path
from typing import Any

from atm_agent import Agent
from fastapi.testclient import TestClient

from atm.db import session_scope
from atm.main import create_app
from atm.models import Role, User
from atm.security import hash_password
from atm.worker.handlers import FAILURE_HOOKS, HANDLERS
from atm.worker.queue import claim, execute

PASSWORD = "una password di prova"
_HASH = hash_password(PASSWORD)
app = create_app()


class Web:
    """A signed-in browser."""

    def __init__(self, role: Role = Role.USER) -> None:
        self.username = f"user-{uuid.uuid4().hex[:8]}"
        with session_scope() as db:
            db.add(User(username=self.username, password_hash=_HASH, role=role))
        self.http = TestClient(app)
        answer = self.http.post("/api/v1/auth/login", json={"username": self.username, "password": PASSWORD})
        assert answer.status_code == 200, answer.text
        self.http.headers["Authorization"] = f"Bearer {answer.json()['access_token']}"

    def ok(self, method: str, path: str, **options: Any) -> Any:
        answer = self.http.request(method, f"/api/v1{path}", **options)
        assert answer.is_success, f"{method} {path}: {answer.status_code} {answer.text}"
        return answer.json() if answer.content else None

    def status(self, method: str, path: str, **options: Any) -> int:
        return self.http.request(method, f"/api/v1{path}", **options).status_code

    def pair(self, name: str = "Telefono", approve: bool = True) -> Agent:
        token = self.ok("POST", "/devices/enrollments")["token"]
        agent = Agent(TestClient(app), {}, lambda _: None)
        agent.enroll(token, name)
        if approve:
            self.ok("POST", f"/devices/{agent.state['device_id']}/approve")
        return agent

    def files(self, backup_id: str, path: str) -> dict[str, Any]:
        return {
            f["name"]: f
            for f in self.ok("GET", f"/backups/{backup_id}/files", params={"path": path})["files"]
        }

    def content(self, version_id: int) -> bytes:
        url = self.ok("POST", f"/files/{version_id}/ticket")["url"]
        answer = TestClient(app).get(url)
        assert answer.status_code == 200, answer.text
        return answer.content


def run_jobs() -> None:
    while job := claim():
        execute(job, HANDLERS, FAILURE_HOOKS)


def write(root: Path, files: dict[str, bytes]) -> None:
    for path, content in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(content)


def backup(web: Web, agent: Agent, root: Path, **options: Any) -> dict[str, Any]:
    result = agent.backup(root, **options)
    run_jobs()
    detail = web.ok("GET", f"/backups/{result['backup_id']}")
    assert detail["status"] == "published", detail["error"]
    return {**detail, "sent_bytes": result["sent_bytes"]}
