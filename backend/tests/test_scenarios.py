"""Acceptance scenarios of the specification, through the public APIs and the reference client."""

import hashlib
import io
import json
import os
import random
import shutil
import subprocess
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from atm_agent import Agent, sha256_of
from fastapi.testclient import TestClient
from helpers import Web, app, backup, run_jobs, write
from sqlalchemy import select

from atm.config import get_settings
from atm.db import session_scope
from atm.engine import store
from atm.events import get_redis
from atm.models import Backup, Device, Repository
from atm.security import decrypt_secret


def noise(size: int, seed: int) -> bytes:
    return random.Random(seed).randbytes(size)


@pytest.fixture
def web() -> Web:
    return Web()


@pytest.fixture
def phone(web: Web) -> Agent:
    return web.pair()


def test_01_registration_is_single_use_and_needs_approval(web: Web) -> None:
    token = web.ok("POST", "/devices/enrollments")["token"]
    agent = Agent(TestClient(app), {}, lambda _: None)
    agent.enroll(token, "Galaxy")
    assert agent.ok("GET", "/status")["status"] == "pending"
    assert agent.call("POST", "/backups", json={"categories": []}).status_code == 403
    again = Agent(TestClient(app), {}, lambda _: None)
    with pytest.raises(Exception, match="401"):
        again.enroll(token, "Ladro")
    device_id = agent.state["device_id"]
    web.ok("POST", f"/devices/{device_id}/approve")
    assert agent.ok("GET", "/status")["status"] == "approved"
    web.ok("POST", f"/devices/{device_id}/revoke")
    with pytest.raises(Exception, match="401"):
        agent.ok("GET", "/status")


def test_02_to_06_incremental_history_and_recovery(web: Web, phone: Agent, tmp_path: Path) -> None:
    original, note = noise(3_000_000, 1), b"prima versione"
    write(tmp_path, {
        "storage/DCIM/Camera/a.jpg": original, "storage/DCIM/Camera/b.jpg": noise(500_000, 2),
        "storage/Documents/nota.txt": note, "storage/Documents/vuoto.txt": b"",
        "storage/Download/strano [x]*? $HOME è.txt": b"caratteri speciali",
    })  # fmt: skip
    first = backup(web, phone, tmp_path)
    assert first["files_added"] == first["file_count"] == 5
    assert first["integrity"] == "sampled"

    # 3-4: one file changes, only that file travels.
    (tmp_path / "storage/Documents/nota.txt").write_bytes(b"seconda versione")
    second = backup(web, phone, tmp_path)
    assert second["sent_bytes"] == len(b"seconda versione")
    assert (second["files_added"], second["files_modified"], second["files_deleted"]) == (0, 1, 0)
    assert second["logical_bytes"] > 3_500_000 > 200_000 > second["stored_bytes"]

    # 5: the previous version is still there.
    old = web.files(first["id"], "storage/Documents")["nota.txt"]
    new = web.files(second["id"], "storage/Documents")["nota.txt"]
    assert web.content(old["id"]) == note
    assert web.content(new["id"]) == b"seconda versione"
    assert [v["sha256"] for v in web.ok("GET", f"/files/{new['id']}/versions")] == [
        new["sha256"], old["sha256"],
    ]  # fmt: skip

    # 6: a deleted file is recovered from the backup that still had it.
    (tmp_path / "storage/DCIM/Camera/a.jpg").unlink()
    third = backup(web, phone, tmp_path)
    assert third["files_deleted"] == 1
    assert "a.jpg" not in web.files(third["id"], "storage/DCIM/Camera")
    assert web.content(web.files(second["id"], "storage/DCIM/Camera")["a.jpg"]["id"]) == original

    # The special names survive, and restic alone sees complete trees in every snapshot.
    odd = web.files(third["id"], "storage/Download")["strano [x]*? $HOME è.txt"]
    assert web.content(odd["id"]) == b"caratteri speciali"
    for item in (first, second, third):
        web.ok("POST", f"/backups/{item['id']}/verify")
    run_jobs()
    assert {web.ok("GET", f"/backups/{b['id']}")["integrity"] for b in (first, second, third)} == {"verified"}

    diff = web.ok("GET", f"/backups/{third['id']}/diff/{first['id']}")
    assert {(i["path"], i["change"]) for i in diff["items"]} == {
        ("storage/DCIM/Camera/a.jpg", "deleted"), ("storage/Documents/nota.txt", "modified"),
    }  # fmt: skip


def test_rename_and_copy_upload_nothing(web: Web, phone: Agent, tmp_path: Path) -> None:
    content = noise(800_000, 3)
    write(tmp_path, {"storage/DCIM/x.jpg": content, "storage/DCIM/keep.jpg": noise(1000, 4)})
    backup(web, phone, tmp_path)
    (tmp_path / "storage/DCIM/x.jpg").rename(tmp_path / "storage/DCIM/y.jpg")
    shutil.copyfile(tmp_path / "storage/DCIM/keep.jpg", tmp_path / "storage/DCIM/copy.jpg")
    shutil.copyfile(tmp_path / "storage/DCIM/keep.jpg", tmp_path / "storage/DCIM/copy2.jpg")
    second = backup(web, phone, tmp_path)
    assert second["sent_bytes"] == 0
    assert (second["files_renamed"], second["files_added"], second["files_deleted"]) == (1, 2, 0)
    assert web.content(web.files(second["id"], "storage/DCIM")["y.jpg"]["id"]) == content


def test_change_that_keeps_size_and_mtime_is_not_missed(web: Web, phone: Agent, tmp_path: Path) -> None:
    file = tmp_path / "storage/Documents/db.bin"
    write(tmp_path, {"storage/Documents/db.bin": b"AAAA"})
    os.utime(file, (1_700_000_000, 1_700_000_000))
    backup(web, phone, tmp_path)
    file.write_bytes(b"BBBB")
    os.utime(file, (1_700_000_000, 1_700_000_000))
    second = backup(web, phone, tmp_path)
    assert web.content(web.files(second["id"], "storage/Documents")["db.bin"]["id"]) == b"BBBB"


def test_07_interrupted_upload_resumes(web: Web, phone: Agent, tmp_path: Path) -> None:
    content = noise(1_000_000, 5)
    write(tmp_path, {"storage/Movies/v.mp4": content})
    entry = phone.scan(tmp_path)[0]
    categories = [{"category": "movies", "included": True}]
    started = phone.ok("POST", "/backups", json={"categories": categories})["backup_id"]
    phone.ok("POST", f"/backups/{started}/entries", json={"entries": [entry]})
    part = tmp_path.parent / "part.bin"
    part.write_bytes(content[:600_000])
    url = f"/backups/{started}/content/{entry['sha256']}"
    digest = {"X-Chunk-SHA256": hashlib.sha256(content[:600_000]).hexdigest()}
    phone.ok("PUT", url, params={"offset": 0}, content=content[:600_000], headers=digest)
    # A repeated chunk (lost response) is refused and tells the right offset.
    repeated = phone.call("PUT", url, params={"offset": 0}, content=content[:600_000], headers=digest)
    assert repeated.status_code == 409 and repeated.json()["detail"]["offset"] == 600_000
    assert phone.call("POST", f"/backups/{started}/commit", json={"file_count": 1}).status_code == 409

    # The phone restarts from scratch: only the missing 400 kB are sent.
    result = backup(web, phone, tmp_path, chunk_size=100_000)
    assert result["sent_bytes"] == 400_000
    assert web.content(web.files(result["id"], "storage/Movies")["v.mp4"]["id"]) == content
    assert web.ok("GET", f"/backups/{started}")["status"] == "aborted"


def test_files_uploaded_together(web: Web, phone: Agent, tmp_path: Path) -> None:
    write(tmp_path, {f"storage/DCIM/{n}.jpg": noise(20_000 + n, 900 + n) for n in range(40)})
    entries = phone.scan(tmp_path)
    body = {"categories": [{"category": "dcim", "included": True}]}
    started = phone.ok("POST", "/backups", json=body)["backup_id"]
    phone.ok("POST", f"/backups/{started}/entries", json={"entries": entries})
    # Inside "with" every request runs on the same event loop, as in production.
    with phone.http, ThreadPoolExecutor(4) as pool:
        sent = pool.map(
            lambda entry: phone.upload(started, tmp_path / entry["path"], entry["sha256"], 0, 9_000), entries
        )
        assert sum(sent) == sum(entry["size"] for entry in entries)
    phone.ok("POST", f"/backups/{started}/commit", json={"file_count": 40})
    run_jobs()
    result = web.ok("GET", f"/backups/{started}")
    assert result["status"] == "published" and result["uploaded_bytes"] == sum(e["size"] for e in entries)


def test_a_large_first_backup_is_archived_in_steps(
    web: Web, phone: Agent, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = {f"storage/DCIM/{n}.jpg": noise(400_000, 50 + n) for n in range(5)}
    write(tmp_path, files)
    monkeypatch.setattr(get_settings(), "checkpoint_bytes", 700_000)
    waiting: list[int] = []

    def archive(_: str) -> None:
        run_jobs()
        blobs = store.device_staging(uuid.UUID(phone.state["device_id"])) / "blobs"
        waiting.append(sum(file.stat().st_size for file in blobs.iterdir()))

    monkeypatch.setattr(phone, "wait", archive)
    last = backup(web, phone, tmp_path)
    assert last["sent_bytes"] == 2_000_000  # Nothing travels twice.
    assert waiting == [0, 0]  # What was archived no longer takes space in the staging area.
    steps = web.ok("GET", "/backups", params={"published_only": True})
    assert [(step["partial"], step["file_count"]) for step in steps] == [(False, 5), (True, 4), (True, 2)]
    for path, content in files.items():
        name = path.rpartition("/")[2]
        assert web.content(web.files(last["id"], "storage/DCIM")[name]["id"]) == content
    done = [n for n in web.ok("GET", "/notifications")["items"] if n["kind"] == "backup_completed"]
    assert len(done) == 1

    # A later step does not treat as deleted, or lose, what the phone had not reached yet.
    write(tmp_path, {f"storage/DCIM/0{n}.jpg": noise(400_000, 60 + n) for n in range(3)})
    (tmp_path / "storage/DCIM/4.jpg").unlink()
    last = backup(web, phone, tmp_path)
    step = web.ok("GET", "/backups", params={"published_only": True})[1]
    assert (step["partial"], step["file_count"], step["files_deleted"]) == (True, 7, 0)
    assert (last["file_count"], last["files_added"], last["files_deleted"]) == (7, 1, 1)
    for item in (step, last):
        web.ok("POST", f"/backups/{item['id']}/verify")
    run_jobs()
    assert web.ok("GET", f"/backups/{step['id']}")["integrity"] == "verified"
    assert web.ok("GET", f"/backups/{last['id']}")["integrity"] == "verified"


def test_reading_while_the_repository_is_locked(web: Web, phone: Agent, tmp_path: Path) -> None:
    """A read that has to wait for its turn returns the file, without restic's own messages in it."""
    write(tmp_path, {"storage/Documents/n.txt": b"contenuto"})
    result = backup(web, phone, tmp_path)
    version = web.files(result["id"], "storage/Documents")["n.txt"]["id"]
    with session_scope() as db:
        device = uuid.UUID(phone.state["device_id"])
        restic = store.open_repository(db.scalars(select(Repository).filter_by(device_id=device)).one())
    locks = restic.path / "locks"
    held = subprocess.Popen(restic._command("prune"), env=restic._environment(), stdout=subprocess.DEVNULL)
    while not (left := [lock for lock in locks.iterdir() if len(lock.name) == 64]):
        assert held.poll() is None
        time.sleep(0.001)
    held.kill()  # Its lock stays behind.
    held.wait()
    release = threading.Timer(3, lambda: [lock.unlink(missing_ok=True) for lock in left])
    release.start()
    try:
        assert web.content(version) == b"contenuto"
        assert not release.is_alive()  # It did wait.
    finally:
        release.join()


def test_a_step_keeps_half_sent_files_and_refuses_a_full_disk(
    web: Web, phone: Agent, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tmp_path, {"storage/DCIM/a.jpg": noise(1000, 70), "storage/DCIM/b.jpg": noise(5000, 71)})
    entries = phone.scan(tmp_path)
    categories = [{"category": "dcim", "included": True}]
    started = phone.ok("POST", "/backups", json={"categories": categories})["backup_id"]
    base = f"/backups/{started}"
    phone.ok("POST", f"{base}/entries", json={"entries": entries})
    commit = {"file_count": 2, "partial": True}
    assert phone.call("POST", f"{base}/commit", json=commit).status_code == 409
    phone.upload(started, tmp_path / "storage/DCIM/a.jpg", entries[0]["sha256"], 0, 1000)
    half = noise(5000, 71)[:3000]
    digest = {"X-Chunk-SHA256": hashlib.sha256(half).hexdigest()}
    target = f"{base}/content/{entries[1]['sha256']}"
    phone.ok("PUT", target, params={"offset": 0}, content=half, headers=digest)
    phone.ok("POST", f"{base}/commit", json=commit)
    run_jobs()
    assert web.ok("GET", base)["file_count"] == 1
    monkeypatch.setattr(get_settings(), "min_free_bytes", 2**62)
    again = phone.call("POST", "/backups", json={"categories": categories})
    assert again.status_code == 507
    monkeypatch.setattr(get_settings(), "min_free_bytes", 0)
    assert backup(web, phone, tmp_path)["sent_bytes"] == 2000


def test_file_that_vanishes_during_the_backup_is_reported(web: Web, phone: Agent, tmp_path: Path) -> None:
    write(tmp_path, {"storage/DCIM/a.jpg": b"a", "storage/DCIM/gone.jpg": b"gone"})
    entries = phone.scan(tmp_path)
    started = phone.ok("POST", "/backups", json={"categories": [{"category": "dcim", "included": True}]})
    base = f"/backups/{started['backup_id']}"
    phone.ok("POST", f"{base}/entries", json={"entries": entries})
    phone.upload(started["backup_id"], tmp_path / "storage/DCIM/a.jpg", entries[0]["sha256"], 0, 100)
    problem = {"path": "storage/DCIM/gone.jpg", "error": "file non trovato"}
    phone.ok("POST", f"{base}/commit", json={"file_count": 1, "errors": [problem]})
    run_jobs()
    result = web.ok("GET", base)
    assert (result["status"], result["file_count"]) == ("published", 1)
    assert result["client_errors"] == [problem]


def _repository(agent: Agent) -> tuple[Path, str]:
    with session_scope() as db:
        repository = db.get_one(Device, agent.state["device_id"]).repository
        return get_settings().repositories_dir / repository.path, decrypt_secret(
            repository.password_encrypted
        )


def test_08_corruption_is_detected(web: Web, phone: Agent, tmp_path: Path) -> None:
    write(tmp_path, {"storage/DCIM/a.jpg": noise(2_000_000, 6)})
    result = backup(web, phone, tmp_path)
    version = web.files(result["id"], "storage/DCIM")["a.jpg"]
    path, _ = _repository(phone)
    pack = max((p for p in (path / "data").rglob("*") if p.is_file()), key=lambda p: p.stat().st_size)
    raw = bytearray(pack.read_bytes())
    raw[len(raw) // 2] ^= 0xFF
    pack.chmod(0o600)
    pack.write_bytes(raw)

    ticket = web.ok("POST", f"/files/{version['id']}/ticket")["url"]
    assert TestClient(app).get(ticket).status_code == 500  # Never served as if it were good.
    web.ok("POST", f"/backups/{result['id']}/verify")
    web.ok("POST", f"/devices/{phone.state['device_id']}/check?full=true")
    run_jobs()
    assert web.ok("GET", f"/backups/{result['id']}")["integrity"] == "corrupt"
    assert web.ok("GET", f"/devices/{phone.state['device_id']}")["repository"]["integrity"] == "corrupt"
    assert "integrity_error" in {n["kind"] for n in web.ok("GET", "/notifications")["items"]}


def test_09_restore_on_a_second_device(web: Web, phone: Agent, tmp_path: Path) -> None:
    source, target = tmp_path / "old", tmp_path / "new"
    write(source, {
        "storage/DCIM/a.jpg": noise(300_000, 7), "storage/DCIM/sub/b.jpg": noise(1000, 8),
        "storage/Music/no.mp3": b"non scelto", "storage/Documents/doc.txt": b"dal backup",
    })  # fmt: skip
    done = backup(web, phone, source)
    write(target, {"storage/Documents/doc.txt": b"gia sul telefono"})
    other = web.pair("Nuovo telefono")
    restore = web.ok("POST", "/restores", json={
        "backup_id": done["id"], "target_device_id": other.state["device_id"],
        "paths": ["storage/DCIM", "storage/Documents/doc.txt"],
    })  # fmt: skip
    answer = other.ok("POST", "/heartbeat", json={"info": {}})
    assert (answer["restores"], answer["app_release"]) == ([restore["id"]], None)
    assert phone.call("GET", f"/restores/{restore['id']}").status_code == 404
    report = other.restore(restore["id"], target)
    assert report == {"restored": 3, "skipped": 0, "failed": []}
    assert not (target / "storage/Music").exists()
    for path in ("storage/DCIM/a.jpg", "storage/DCIM/sub/b.jpg"):
        assert sha256_of(target / path) == sha256_of(source / path)
    assert (target / "storage/Documents/doc.txt").read_bytes() == b"gia sul telefono"
    assert (target / "storage/Documents/doc (ripristinato).txt").read_bytes() == b"dal backup"
    assert web.ok("GET", "/restores")[0]["status"] == "completed"


def test_09_apps_and_messages_wait_for_the_person(web: Web, phone: Agent, tmp_path: Path) -> None:
    write(tmp_path, {
        "apks/org.example.a/7/base.apk": noise(5000, 3), "apks/org.example.b/1/base.apk": noise(5000, 4),
        "data/messages/messages.json": b'{"messages": []}',
    })  # fmt: skip
    done = backup(web, phone, tmp_path)
    restore = web.ok("POST", "/restores", json={
        "backup_id": done["id"], "target_device_id": phone.state["device_id"],
        "paths": ["apks/org.example.a", "data/messages/messages.json"],
    })  # fmt: skip
    path = f"/restores/{restore['id']}"
    plan = phone.ok("GET", path)["files"]
    assert [f["path"] for f in plan] == ["apks/org.example.a/7/base.apk", "data/messages/messages.json"]
    installed = {"apps": [{"package": "org.example.a", "state": "installed"}]}
    assert phone.call("POST", f"{path}/items", json=installed).status_code == 409  # Not received yet.
    phone.ok("POST", f"{path}/report", json={
        "restored": 0, "skipped": 0, "apps": [{"package": "org.example.a", "state": "waiting"}],
        "messages": {"state": "waiting"},
    })  # fmt: skip
    assert "attendono una conferma" in web.ok("GET", "/notifications")["items"][0]["body"]
    assert web.ok("GET", "/restores")[0]["report"]["apps"][0]["state"] == "waiting"

    phone.ok("POST", f"{path}/items", json=installed)
    unknown = {"apps": [{"package": "org.example.zzz", "state": "installed"}]}
    phone.ok("POST", f"{path}/items", json=unknown)
    imported = {"state": "imported", "imported": 3, "already_present": 2, "left_out": 1}
    phone.ok("POST", f"{path}/items", json={"messages": imported})
    report = web.ok("GET", "/restores")[0]["report"]
    assert [(app["package"], app["state"]) for app in report["apps"]] == [("org.example.a", "installed")]
    assert report["messages"] == {**imported, "detail": ""}
    other = web.pair("Altro telefono")
    assert other.call("POST", f"{path}/items", json=installed).status_code == 404


def test_09_apps_from_the_play_store(web: Web, phone: Agent, tmp_path: Path) -> None:
    listed = [
        {"package": "org.example.a", "label": "Prima", "installer": "com.android.vending"},
        {"package": "org.example.b", "label": "Seconda", "installer": None},
    ]
    write(tmp_path, {
        "apks/org.example.b/1/base.apk": noise(5000, 4),
        "data/apps/inventory.json": json.dumps({"apps": listed}).encode(),
    })  # fmt: skip
    done = backup(web, phone, tmp_path)
    apps = web.ok("GET", f"/backups/{done['id']}/apps")["items"]
    assert [(app["from_play_store"], app["apk_available"]) for app in apps] == [(True, False), (False, True)]
    body = {"backup_id": done["id"], "target_device_id": phone.state["device_id"]}
    for paths in (["play/org.example.zzz"], ["play/org.example.zzz", "apks"]):
        assert web.status("POST", "/restores", json={**body, "paths": paths}) == 422

    # No package travels for an application of the store, and the copy wins when both were chosen.
    chosen = ["play/org.example.a", "play/org.example.b", "apks/org.example.b"]
    path = f"/restores/{web.ok('POST', '/restores', json={**body, 'paths': chosen})['id']}"
    plan = phone.ok("GET", path)
    assert [f["path"] for f in plan["files"]] == ["apks/org.example.b/1/base.apk"]
    assert plan["play_apps"] == [{"package": "org.example.a", "label": "Prima"}]

    only = web.ok("POST", "/restores", json={**body, "paths": ["play/org.example.a"]})
    path = f"/restores/{only['id']}"
    assert phone.ok("GET", path)["files"] == []
    app = {"package": "org.example.a", "source": "play"}
    phone.ok(
        "POST", f"{path}/report", json={"restored": 0, "skipped": 0, "apps": [{**app, "state": "waiting"}]}
    )
    phone.ok("POST", f"{path}/items", json={"apps": [{**app, "state": "installed"}]})
    restores = {restore["id"]: restore for restore in web.ok("GET", "/restores")}
    assert restores[only["id"]]["report"]["apps"] == [{**app, "state": "installed", "detail": ""}]


def test_11_zip_and_browsing_after_the_phone_is_gone(web: Web, phone: Agent, tmp_path: Path) -> None:
    write(
        tmp_path,
        {"storage/DCIM/a.jpg": noise(100_000, 9), "storage/DCIM/c/b.txt": b"b", "storage/Music/m": b"m"},
    )
    done = backup(web, phone, tmp_path)
    web.ok("POST", f"/devices/{phone.state['device_id']}/revoke")
    root = web.ok("GET", f"/backups/{done['id']}/files", params={"path": "storage"})
    assert [(f["name"], f["file_count"]) for f in root["folders"]] == [("DCIM", 2), ("Music", 1)]
    url = web.ok("POST", f"/backups/{done['id']}/zip-ticket", json={"paths": ["storage/DCIM"]})["url"]
    with zipfile.ZipFile(io.BytesIO(TestClient(app).get(url).content)) as archive:
        assert archive.testzip() is None
        assert sorted(archive.namelist()) == ["storage/DCIM/a.jpg", "storage/DCIM/c/b.txt"]
        assert archive.read("storage/DCIM/a.jpg") == noise(100_000, 9)


def test_12_snapshots_are_usable_with_restic_alone(web: Web, phone: Agent, tmp_path: Path) -> None:
    """Without database and application, restic and the repository password are enough."""
    source, target = tmp_path / "source", tmp_path / "target"
    write(source, {"storage/DCIM/a.jpg": noise(400_000, 10), "storage/Documents/n.txt": b"uno"})
    backup(web, phone, source)
    write(source, {"storage/Documents/n.txt": b"due"})
    backup(web, phone, source)
    path, password = _repository(phone)
    copy = tmp_path / "offsite"
    shutil.copytree(path, copy)
    subprocess.run(
        ["restic", "--no-cache", "-r", str(copy), "restore", "latest", "--target", str(target)],
        env={**os.environ, "RESTIC_PASSWORD": password}, check=True, capture_output=True,
    )  # fmt: skip
    assert (target / "storage/DCIM/a.jpg").read_bytes() == noise(400_000, 10)
    assert (target / "storage/Documents/n.txt").read_bytes() == b"due"
    assert '"format": 1' in (target / ".atm/manifest.json").read_text()


def test_deletion_retention_and_protection(web: Web, phone: Agent, tmp_path: Path) -> None:
    device = phone.state["device_id"]
    ids = []
    for index in range(4):
        write(tmp_path, {"storage/Documents/n.txt": f"v{index}".encode(), "storage/DCIM/fixed.jpg": b"fisso"})
        ids.append(backup(web, phone, tmp_path)["id"])
    # The newest goes away: the next backup must build on the one before it.
    web.ok("DELETE", f"/backups/{ids[3]}")
    run_jobs()
    assert web.status("GET", f"/backups/{ids[3]}/files") == 409
    assert web.content(web.files(ids[2], "storage/Documents")["n.txt"]["id"]) == b"v2"
    fifth = backup(web, phone, tmp_path)
    assert fifth["files_modified"] == 1 and fifth["file_count"] == 2
    assert web.content(web.files(fifth["id"], "storage/Documents")["n.txt"]["id"]) == b"v3"

    web.ok("PUT", f"/backups/{ids[0]}/protection", json={"protected": True})
    assert web.status("DELETE", f"/backups/{ids[0]}") == 409
    policy = {"keep_all_hours": 0, "hourly": 0, "daily": 1, "weekly": 0, "monthly": 0, "yearly": 0}
    web.ok("PATCH", f"/devices/{device}", json={"retention": policy})
    last = backup(web, phone, tmp_path)
    left = web.ok("GET", "/backups", params={"device_id": device, "published_only": True})
    assert {b["id"] for b in left} == {ids[0], last["id"]}
    web.ok("POST", f"/devices/{device}/prune")
    run_jobs()
    assert web.content(web.files(ids[0], "storage/Documents")["n.txt"]["id"]) == b"v0"
    assert web.content(web.files(last["id"], "storage/DCIM")["fixed.jpg"]["id"]) == b"fisso"
    assert phone.call("DELETE", f"/backups/{ids[0]}").status_code == 405


def test_excluded_category_is_not_a_deletion(web: Web, phone: Agent, tmp_path: Path) -> None:
    write(tmp_path, {"storage/DCIM/a.jpg": b"a", "storage/Music/m.mp3": b"m"})
    backup(web, phone, tmp_path)
    categories = [
        {"category": "dcim", "included": True},
        {"category": "music", "included": False, "reason": "permesso negato"},
    ]
    second = backup(web, phone, tmp_path, categories=categories)
    assert second["files_deleted"] == 0 and second["file_count"] == 1
    third = backup(web, phone, tmp_path)
    assert third["sent_bytes"] == 0 and third["file_count"] == 2


def test_failed_snapshot_is_never_published(
    web: Web, phone: Agent, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If restic and the server disagree on what changed, the snapshot is dropped."""
    from atm.engine import snapshot

    write(tmp_path, {"storage/DCIM/a.jpg": b"a", "storage/DCIM/b.jpg": b"b"})
    first = backup(web, phone, tmp_path)
    build = snapshot._build_tree

    def break_a_placeholder(db, device, tree, changes, current):  # type: ignore[no-untyped-def]
        mtimes = build(db, device, tree, changes, current)
        os.utime(tree / "storage/DCIM/a.jpg", (1, 1))
        return mtimes

    monkeypatch.setattr(snapshot, "_build_tree", break_a_placeholder)
    write(tmp_path, {"storage/DCIM/b.jpg": b"bb"})
    failing = phone.backup(tmp_path)["backup_id"]
    from sqlalchemy import update

    from atm.models import Job, utcnow

    for _ in range(3):
        run_jobs()
        with session_scope() as db:
            db.execute(update(Job).where(Job.status == "queued").values(run_after=utcnow()))
    assert web.ok("GET", f"/backups/{failing}")["status"] == "failed"
    path, password = _repository(phone)
    from atm.engine.restic import ResticRepository

    assert [s["id"] for s in ResticRepository(path, password).snapshots()] == [first["snapshot_id"]]
    monkeypatch.undo()
    retry = backup(web, phone, tmp_path)
    assert retry["sent_bytes"] == 0  # What the failed attempt uploaded is reused.
    with session_scope() as db:
        assert db.get_one(Backup, retry["id"]).seq == 2
    assert not store.device_staging(phone.state["device_id"]).exists()


def test_wireless_pairing_code_reaches_only_the_owner_and_expires() -> None:
    owner, other = Web(), Web()
    phone = owner.pair("M51")
    offer = {"service": "atm-Ab12", "password": "0123456789abcdefABCDEF"}
    assert owner.ok("GET", "/devices/wireless-pairings") == []
    phone.ok("PUT", "/wireless-pairing", json=offer)
    [shown] = owner.ok("GET", "/devices/wireless-pairings")
    assert shown["device_name"] == "M51"
    assert shown["qr_payload"] == "WIFI:T:ADB;S:atm-Ab12;P:0123456789abcdefABCDEF;;"
    assert other.ok("GET", "/devices/wireless-pairings") == []
    [key] = get_redis().keys("atm:wireless:*")
    assert 0 < get_redis().ttl(key) <= 300
    # Nothing that would add fields to the QR code.
    assert phone.call("PUT", "/wireless-pairing", json=offer | {"service": "a;P:x"}).status_code == 422
    phone.ok("DELETE", "/wireless-pairing")
    assert owner.ok("GET", "/devices/wireless-pairings") == []
