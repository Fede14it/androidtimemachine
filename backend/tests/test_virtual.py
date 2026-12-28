"""The dashboard's API against the real orchestrator, with only Android itself replaced.

Real virtual phones are tested by tests/e2e/virtual.py, which needs KVM.
"""

import asyncio
import json
import shutil
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

import orchestrator
import pytest
from aiohttp import web as aio
from fastapi.testclient import TestClient
from helpers import Web, app, backup, write
from pydantic import SecretStr
from starlette.websockets import WebSocketDisconnect

from atm.api.virtual import _files_bytes
from atm.config import get_settings
from atm.db import session_scope
from atm.models import Backup, VirtualPhone, utcnow
from atm.worker import scheduler

TOKEN = "t" * 40
PACKET = b"\x80" + bytes(11)
tokens: list[str] = []
controls: list[bytes] = []
refreshed: list[str] = []


async def _nothing(*_: Any) -> None:
    pass


async def _recover(self: orchestrator.Phone, token: str, *options: str) -> None:
    tokens.append(token)
    refreshed.extend(options)
    self.update(report={"files": {"expected": 1, "recovered": 1}})


async def _show(_: orchestrator.Phone, socket: aio.WebSocketResponse) -> None:
    await socket.send_bytes(PACKET)
    async for message in socket:
        controls.append(orchestrator.control_message(json.loads(message.data)))
        await socket.send_bytes(PACKET)


@pytest.fixture
def service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    (tmp_path / "phones").mkdir()
    monkeypatch.setattr(orchestrator, "DATA", tmp_path)
    monkeypatch.setattr(orchestrator, "TOKEN", TOKEN)
    monkeypatch.setattr(orchestrator, "BASE_DISK_MB", 1)
    for name in ("create", "boot", "shut_down", "snapshot"):
        monkeypatch.setattr(orchestrator.Phone, name, _nothing)
    monkeypatch.setattr(orchestrator.Phone, "recover", _recover)
    monkeypatch.setattr(orchestrator, "show", _show)
    orchestrator.PHONES.clear()
    tokens.clear()
    controls.clear()
    refreshed.clear()
    server = aio.Application(middlewares=[orchestrator.guard])
    server.add_routes(orchestrator.routes)
    loop = asyncio.new_event_loop()
    runner = aio.AppRunner(server, shutdown_timeout=1)
    loop.run_until_complete(runner.setup())
    loop.run_until_complete(aio.TCPSite(runner, "127.0.0.1", 0).start())
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(get_settings(), "virtual_url", f"http://127.0.0.1:{runner.addresses[0][1]}")
    monkeypatch.setattr(get_settings(), "virtual_token", SecretStr(TOKEN))
    yield
    asyncio.run_coroutine_threadsafe(runner.cleanup(), loop).result(10)
    loop.call_soon_threadsafe(loop.stop)
    thread.join()


def _wait(web: Web, status: str) -> dict[str, Any]:
    for _ in range(100):
        phone = web.ok("GET", "/virtual")["phones"][0]
        if phone["status"] == status:
            return phone
        time.sleep(0.02)
    raise AssertionError(phone)


def _backup(web: Web, tmp_path: Path) -> str:
    write(tmp_path / "phone", {"storage/DCIM/a.jpg": b"foto"})
    return backup(web, web.pair(), tmp_path / "phone")["id"]


def test_without_the_service_nothing_is_offered() -> None:
    assert Web().ok("GET", "/virtual") == {"available": False, "reason": "not_configured", "phones": []}


def test_life_of_a_virtual_phone(service: None, tmp_path: Path) -> None:
    web, stranger = Web(), Web()
    backup_id = _backup(web, tmp_path)
    body = {"backup_id": backup_id, "name": "Ieri", "expires_hours": None}
    assert stranger.status("POST", "/virtual", json=body) == 404
    phone_id = web.ok("POST", "/virtual", json=body)["id"]
    phone = _wait(web, "running")
    assert phone["report"]["files"]["recovered"] == 1 and phone["network"] is False
    # Only one phone fits at a time, and the refusal explains it.
    refused = web.http.post("/api/v1/virtual", json=body)
    assert refused.status_code == 409 and "spegnine uno" in refused.json()["detail"]
    assert len(web.ok("GET", "/virtual")["phones"]) == 1

    assert stranger.ok("GET", "/virtual")["phones"] == []
    for method, path in (("POST", "/stop"), ("DELETE", ""), ("POST", "/snapshots/a/save")):
        assert stranger.status(method, f"/virtual/{phone_id}{path}") == 404

    web.ok("POST", f"/virtual/{phone_id}/snapshots/prima/save")
    assert _wait(web, "running")["snapshots"] == ["prima"]
    assert web.status("POST", f"/virtual/{phone_id}/snapshots/prima/save") == 409
    web.ok("POST", f"/virtual/{phone_id}/snapshots/prima/load")
    web.ok("POST", f"/virtual/{phone_id}/snapshots/prima/delete")
    assert _wait(web, "running")["snapshots"] == []

    web.ok("POST", f"/virtual/{phone_id}/restart")
    _wait(web, "running")
    web.ok("POST", f"/virtual/{phone_id}/stop")
    _wait(web, "stopped")
    web.ok("POST", f"/virtual/{phone_id}/start")
    _wait(web, "running")
    web.ok("DELETE", f"/virtual/{phone_id}")
    assert web.ok("GET", "/virtual")["phones"] == []
    assert not list((tmp_path / "phones").iterdir())


def test_the_recovery_token_reads_one_backup_only(service: None, tmp_path: Path) -> None:
    web = Web()
    agent = web.pair()
    write(tmp_path / "phone", {"storage/DCIM/a.jpg": b"foto"})
    first = backup(web, agent, tmp_path / "phone")["id"]
    second = backup(web, agent, tmp_path / "phone")["id"]
    web.ok("POST", "/virtual", json={"backup_id": first, "name": "x"})
    _wait(web, "running")
    client = TestClient(app, headers={"Authorization": f"Bearer {tokens[0]}"})

    def answer(method: str, path: str, **options: Any) -> int:
        return client.request(method, f"/api/v1{path}", **options).status_code

    selection = {"json": {"paths": ["storage"]}}
    assert answer("POST", f"/backups/{first}/zip-ticket", **selection) == 200
    assert answer("GET", f"/backups/{first}/contacts") != 401
    assert answer("POST", f"/backups/{second}/zip-ticket", **selection) == 401
    for method, path in (
        ("GET", "/backups"), ("GET", "/auth/me"), ("GET", "/virtual"), ("DELETE", f"/backups/{first}"),
        ("GET", f"/backups/{first}"), ("GET", f"/backups/{first}/compare/{second}"),
        ("POST", f"/backups/{first}/verify"),
    ):  # fmt: skip
        assert answer(method, path) in (401, 404, 405), path


def test_screen_reaches_only_the_owner(service: None, tmp_path: Path) -> None:
    web, stranger = Web(), Web()
    phone_id = web.ok("POST", "/virtual", json={"backup_id": _backup(web, tmp_path), "name": "x"})["id"]
    _wait(web, "running")
    path = f"/api/v1/virtual/{phone_id}/screen"
    with web.http.websocket_connect(path) as socket:
        socket.send_text(web.http.headers["Authorization"].removeprefix("Bearer "))
        assert socket.receive_bytes() == PACKET
        touch = {"type": "touch", "action": 0, "pointer": 0, "x": 5, "y": 6, "width": 100, "height": 200}
        socket.send_text(json.dumps(touch))
        assert socket.receive_bytes() == PACKET
    assert controls[0][:2] == b"\x02\x00" and len(controls[0]) == 32
    for token in (stranger.http.headers["Authorization"].removeprefix("Bearer "), "no"):
        with web.http.websocket_connect(path) as socket:
            socket.send_text(token)
            with pytest.raises(WebSocketDisconnect):
                socket.receive_bytes()


def test_refresh_brings_only_the_files_of_the_newest_backup(service: None, tmp_path: Path) -> None:
    web = Web()
    agent = web.pair()
    write(tmp_path / "phone", {"storage/DCIM/a.jpg": b"foto"})
    first = backup(web, agent, tmp_path / "phone")["id"]
    phone_id = web.ok("POST", "/virtual", json={"backup_id": first, "name": "x"})["id"]
    _wait(web, "running")
    assert web.status("POST", f"/virtual/{phone_id}/refresh") == 409
    assert refreshed == []
    second = backup(web, agent, tmp_path / "phone")["id"]
    assert Web().status("POST", f"/virtual/{phone_id}/refresh") == 404
    web.ok("POST", f"/virtual/{phone_id}/refresh")
    assert _wait(web, "running")["backup_id"] == second
    assert refreshed == ["--only", "files"]
    started = [n for n in web.ok("GET", "/notifications")["items"] if n["kind"] == "virtual_phone_started"]
    assert len(started) == 1


def test_only_the_chosen_folders_are_copied(service: None, tmp_path: Path) -> None:
    web = Web()
    agent = web.pair()
    write(tmp_path / "phone", {"storage/DCIM/a.jpg": b"foto", "storage/Down_load/b.txt": b"testo"})
    write(tmp_path / "phone", {"storage/Download/c.txt": b"altro testo"})
    body = {"backup_id": backup(web, agent, tmp_path / "phone")["id"], "name": "x"}
    for bad in (["DCIM/Camera"], [""]):
        assert web.status("POST", "/virtual", json={**body, "folders": bad}) == 422
    web.ok("POST", "/virtual", json={**body, "folders": ["Down_load"]})
    assert _wait(web, "running")["folders"] == ["Down_load"]
    (phone,) = orchestrator.PHONES.values()
    assert phone.chosen() == ["--folders", '["Down_load"]']
    with session_scope() as db:
        source = db.get_one(Backup, uuid.UUID(body["backup_id"]))
        sizes = [_files_bytes(db, source, folders) for folders in (None, ["Down_load"], [])]
    assert sizes == [20, 5, 0]  # Only the size of what is copied: "_" is not a wildcard.
    assert web.ok("GET", "/virtual")["service"]["max_files_bytes"] > 0


def test_files_go_in_and_out(service: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shared = tmp_path / "Download"
    shared.mkdir()

    async def adb(_: orchestrator.Phone, *arguments: str, **__: float) -> str:
        if arguments[0] == "push":
            shutil.copyfile(arguments[1], shared / Path(arguments[2]).name)
        elif arguments[0] == "pull":
            shutil.copyfile(shared / Path(arguments[1]).name, arguments[2])
        elif arguments[1].startswith("cd "):
            return "\n".join(f"{file.stat().st_size} 5 {file.name}" for file in shared.iterdir())
        return ""

    monkeypatch.setattr(orchestrator.Phone, "adb", adb)
    web, stranger = Web(), Web()
    phone_id = web.ok("POST", "/virtual", json={"backup_id": _backup(web, tmp_path), "name": "x"})["id"]
    _wait(web, "running")
    files = f"/virtual/{phone_id}/files"
    name = "nota è #1?.txt"
    path = f"{files}/{quote(name)}"
    assert web.ok("PUT", path, content=b"uno") == {"name": name}
    # A second file with the same name does not replace the first.
    assert web.ok("PUT", path, content=b"due!") == {"name": "nota è #1? (1).txt"}
    assert {file["name"]: file["size"] for file in web.ok("GET", files)} == {name: 3, "nota è #1? (1).txt": 4}
    assert web.http.get(f"/api/v1{path}").content == b"uno"
    assert web.status("GET", f"{files}/altro.txt") == 404
    assert web.status("PUT", f"{files}/{quote('a/b', safe='')}", content=b"") in (404, 405)
    assert web.status("PUT", f"{files}/{quote('a' + chr(10))}", content=b"") == 409
    for method in ("GET", "PUT"):
        assert stranger.status(method, path) == 404
    monkeypatch.setattr(orchestrator, "MAX_FILE_BYTES", 2)
    assert web.status("PUT", path, content=b"tre") == 409


def test_a_phone_nobody_looks_at_is_powered_off(service: None, tmp_path: Path) -> None:
    web = Web()
    web.ok("POST", "/virtual", json={"backup_id": _backup(web, tmp_path), "name": "x"})
    _wait(web, "running")
    (phone,) = orchestrator.PHONES.values()
    assert not phone.idle
    phone.last_used -= orchestrator.IDLE_MINUTES * 60 + 1
    phone.viewers = 1
    assert not phone.idle
    phone.viewers = 0
    assert phone.idle
    with pytest.raises(TimeoutError):
        asyncio.run(asyncio.wait_for(orchestrator.watch(), 0.3))
    assert _wait(web, "stopped")


def test_only_known_controls_are_accepted() -> None:
    assert orchestrator.control_message({"type": "text", "text": "è"}) == b"\x01\x00\x00\x00\x02\xc3\xa8"
    for bad in (
        {"type": "start_app"},
        {"type": "text", "text": ""},
        {"type": "key", "action": 9, "code": 3, "meta": 0},
        {"type": "touch", "action": 0, "pointer": 0, "x": -1, "y": 0, "width": 1, "height": 1},
    ):  # fmt: skip
        with pytest.raises(ValueError):
            orchestrator.control_message(bad)


@pytest.mark.parametrize(("presses", "landscape"), [(1, True), (2, False), (3, True)])
def test_a_rotation_lost_by_android_is_asked_again(
    presses: int, landscape: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    phone = orchestrator.Phone(tmp_path, {"id": "x"})
    asked: list[str] = []
    screen = {"wide": False}
    sleep = asyncio.sleep

    async def adb(*arguments: str, **_: Any) -> str:
        await sleep(0)
        if arguments[1] == "dumpsys window displays":
            return "init=1080x2400 420dpi cur=" + ("2400x1080" if screen["wide"] else "1080x2400")
        asked.append(arguments[1])
        if len(asked) % 2 == 0:  # Android is busy the other times.
            screen["wide"] = arguments[1].endswith("1")
        return ""

    async def press() -> None:
        monkeypatch.setattr(asyncio, "sleep", lambda _: sleep(0))
        for _ in range(presses):
            phone.rotate()
            await sleep(0)
        assert phone.turning
        await phone.turning

    monkeypatch.setattr(phone, "adb", adb)
    asyncio.run(press())
    assert screen["wide"] == landscape
    assert len(asked) <= orchestrator.ROTATION_TRIES


def test_expired_phones_are_forgotten(service: None, tmp_path: Path) -> None:
    web = Web()
    phone_id = web.ok("POST", "/virtual", json={"backup_id": _backup(web, tmp_path), "name": "x"})["id"]
    with session_scope() as db:
        for phone in db.query(VirtualPhone):
            phone.expires_at = utcnow()
    scheduler.tick()
    assert web.ok("GET", "/virtual")["phones"] == [], phone_id


def test_the_service_deletes_expired_phones(service: None, tmp_path: Path) -> None:
    web = Web()
    web.ok("POST", "/virtual", json={"backup_id": _backup(web, tmp_path), "name": "x", "expires_hours": 1})
    _wait(web, "running")
    (phone,) = orchestrator.PHONES.values()
    phone.state["expires_at"] = time.time() - 1
    with pytest.raises(TimeoutError):
        asyncio.run(asyncio.wait_for(orchestrator.watch(), 0.3))
    assert not orchestrator.PHONES and not phone.folder.exists()
    assert web.ok("GET", "/virtual")["phones"][0]["status"] == "missing"


def test_adb_is_restarted_when_a_loaded_snapshot_does_not_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    phone = orchestrator.Phone(tmp_path, {"id": "x"})
    commands: list[str] = []

    async def run(*command: str, **_: Any) -> str:
        commands.append(command[-1])
        if command[-1].startswith("getprop"):
            if "kill-server" not in commands:
                raise TimeoutError
            return "1\r"
        return "OK"

    async def pause(_: float) -> None:
        pass

    monkeypatch.setattr(orchestrator, "run", run)
    monkeypatch.setattr(orchestrator.asyncio, "sleep", pause)
    monkeypatch.setattr(phone, "inside", lambda *command: list(command))
    phone.emulator = SimpleNamespace(returncode=None)  # type: ignore[assignment]
    asyncio.run(phone.snapshot("load", "prima"))
    probe = "getprop sys.boot_completed"
    assert commands[:4] == ["prima", probe, "kill-server", probe]
