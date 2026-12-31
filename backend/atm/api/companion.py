"""API used by the Android companion. No endpoint here can delete or alter a published backup."""

import asyncio
import hashlib
import json
import os
import shutil
import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse as FileDownload
from pydantic import BaseModel, Field
from sqlalchemy import String, delete, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from atm import app_release, events, sessions
from atm.api import schemas
from atm.api.devices import WIRELESS_PAIRING_SECONDS, wireless_pairing_key
from atm.api.restores import play_store_apps, selected_files
from atm.config import get_settings
from atm.deps import ApprovedDevice, Db, EnrolledDevice, audit, client_ip
from atm.engine import snapshot, store
from atm.events import get_redis, too_many_attempts
from atm.models import (
    OPEN_BACKUP_STATUSES,
    Backup,
    BackupStatus,
    Device,
    DeviceStatus,
    Enrollment,
    FileVersion,
    PendingEntry,
    RestoreRequest,
    User,
    any_of,
    utcnow,
)
from atm.notify import notify
from atm.security import hash_token, issue_jwt
from atm.worker.queue import enqueue

router = APIRouter(prefix="/api/device/v1", tags=["companion"])


class EnrollBody(BaseModel):
    token: str = Field(max_length=200)
    installation_id: uuid.UUID
    name: str = Field(min_length=1, max_length=200)
    info: schemas.DeviceInfo = Field(default_factory=schemas.DeviceInfo)


class DeviceTokens(BaseModel):
    device_id: uuid.UUID
    access_token: str
    expires_in: int
    refresh_token: str


class RefreshBody(BaseModel):
    refresh_token: str = Field(max_length=200)


class WirelessPairingBody(BaseModel):
    """What the phone's own settings read from a QR code to pair this app with wireless debugging."""

    # Nothing that has a meaning of its own in the text of the QR code.
    service: str = Field(pattern=r"^[A-Za-z0-9-]{1,40}$")
    password: str = Field(pattern=r"^[A-Za-z0-9]{16,64}$")


class HeartbeatBody(BaseModel):
    info: schemas.DeviceInfo
    next_backup_at: datetime | None = None


class StartBody(BaseModel):
    trigger: Literal["manual", "scheduled", "retry"] = "manual"
    categories: list[schemas.CategoryState] = Field(max_length=100)


class EntriesBody(BaseModel):
    entries: list[schemas.FileEntry] = Field(max_length=2000)


class CommitBody(BaseModel):
    file_count: int = Field(ge=0)
    # The phone goes on with another backup: what it has not sent yet is not missing.
    partial: bool = False
    errors: list[schemas.ClientError] = Field(default_factory=list, max_length=5000)


class RestoredApp(BaseModel):
    package: str = Field(min_length=1, max_length=255)
    # Android lets nobody install an application without the person's confirmation on the phone.
    state: Literal["waiting", "installed", "already_installed", "failed", "discarded"]
    detail: str = Field("", max_length=1000)
    source: Literal["backup", "play"] = "backup"


class RestoredMessages(BaseModel):
    state: Literal["waiting", "imported", "failed", "discarded"]
    imported: int = Field(0, ge=0)
    already_present: int = Field(0, ge=0)
    # Multimedia messages, and texts without a number.
    left_out: int = Field(0, ge=0)
    detail: str = Field("", max_length=1000)


class RestoreItemsBody(BaseModel):
    """What the person has to confirm on the phone, and later what became of it."""

    apps: list[RestoredApp] = Field(default_factory=list, max_length=5000)
    messages: RestoredMessages | None = None


class RestoreReportBody(RestoreItemsBody):
    restored: int = Field(ge=0)
    skipped: int = Field(ge=0)
    failed: list[schemas.ClientError] = Field(default_factory=list, max_length=5000)


# --- registration ------------------------------------------------------------------------------------


def _tokens(device: Device, refresh_token: str) -> DeviceTokens:
    lifetime = timedelta(minutes=get_settings().access_token_minutes)
    return DeviceTokens(
        device_id=device.id,
        access_token=issue_jwt("device", device.id, lifetime),
        expires_in=int(lifetime.total_seconds()),
        refresh_token=refresh_token,
    )


@router.post("/enroll", status_code=201)
def enroll(body: EnrollBody, request: Request, db: Db) -> DeviceTokens:
    if too_many_attempts(f"enroll:{client_ip(request)}", 10):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts, retry in a minute")
    enrollment = db.scalar(
        select(Enrollment).where(Enrollment.token_hash == hash_token(body.token)).with_for_update()
    )
    if enrollment is None or enrollment.used_at or enrollment.expires_at < utcnow():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Registration code not valid or expired")
    device = db.scalar(
        select(Device).where(
            Device.owner_id == enrollment.user_id, Device.installation_id == body.installation_id
        )
    )
    if device is None:
        device = Device(owner_id=enrollment.user_id, installation_id=body.installation_id, name=body.name)
        device.policy = schemas.BackupPolicy().model_dump()
        db.add(device)
        db.flush()
        store.create_repository(db, device)
    else:
        sessions.revoke_all(db, device_id=device.id)
    # A known installation needs a new approval too: its earlier access may have been revoked.
    device.status = DeviceStatus.PENDING
    device.info = body.info.model_dump(exclude_none=True)
    device.last_seen_at = utcnow()
    enrollment.used_at, enrollment.device_id = utcnow(), device.id
    lifetime = timedelta(days=get_settings().device_refresh_token_days)
    refresh_token = sessions.open_session(db, lifetime, device_id=device.id, user_agent="companion")
    owner = db.get_one(User, enrollment.user_id)
    audit(db, request, owner.username, "device_enrolled", device.id, name=device.name)
    notify(
        db, "device_pending", f"{device.name} chiede di collegarsi",
        body="Approva il dispositivo dalla dashboard.", user_id=owner.id, device_id=device.id,
    )  # fmt: skip
    db.commit()
    events.publish("device", user_id=owner.id, id=device.id, status=device.status)
    return _tokens(device, refresh_token)


@router.post("/token")
def refresh(body: RefreshBody, db: Db) -> DeviceTokens:
    rotated = sessions.rotate(
        db, body.refresh_token, timedelta(days=get_settings().device_refresh_token_days)
    )
    device = db.get(Device, rotated[0].device_id) if rotated and rotated[0].device_id else None
    if rotated is None or device is None or device.status == DeviceStatus.REVOKED:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Device is no longer authorized")
    db.commit()
    return _tokens(device, rotated[1])


@router.put("/wireless-pairing", status_code=204)
def offer_wireless_pairing(body: WirelessPairingBody, device: ApprovedDevice) -> None:
    """Show a QR code in the owner's dashboard for a few minutes. It is never written to the database."""
    payload = f"WIFI:T:ADB;S:{body.service};P:{body.password};;"
    get_redis().setex(wireless_pairing_key(device.id), WIRELESS_PAIRING_SECONDS, json.dumps(payload))


@router.delete("/wireless-pairing", status_code=204)
def withdraw_wireless_pairing(device: EnrolledDevice) -> None:
    get_redis().delete(wireless_pairing_key(device.id))


@router.get("/status")
def device_status(device: EnrolledDevice, db: Db) -> dict[str, Any]:
    device.last_seen_at = utcnow()
    db.commit()
    return {"device_id": device.id, "name": device.name, "status": device.status}


@router.post("/heartbeat")
def heartbeat(body: HeartbeatBody, device: ApprovedDevice, db: Db) -> dict[str, Any]:
    """Report the phone's state and receive its settings."""
    device.info = body.info.model_dump(exclude_none=True)
    device.next_backup_at = body.next_backup_at
    device.last_seen_at = utcnow()
    db.commit()
    events.publish("device", user_id=device.owner_id, id=device.id, status=device.status)
    pending = db.scalars(
        select(RestoreRequest.id).where(
            RestoreRequest.target_device_id == device.id, RestoreRequest.status.in_(["pending", "running"])
        )
    )
    return {
        "policy": schemas.BackupPolicy(**device.policy).model_dump(),
        "restores": list(pending),
        "app_release": app_release.current(),
    }


# --- upload ------------------------------------------------------------------------------------------


def _open_backup(db: Session, device: Device, backup_id: uuid.UUID) -> Backup:
    backup = db.scalar(select(Backup).where(Backup.id == backup_id, Backup.device_id == device.id))
    if backup is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Backup not found")
    if backup.status != BackupStatus.UPLOADING:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Backup is {backup.status}")
    backup.last_activity_at = device.last_seen_at = utcnow()
    return backup


@router.post("/backups")
def start_backup(body: StartBody, device: ApprovedDevice, db: Db) -> dict[str, Any]:
    """Open a backup. An interrupted one is replaced; what it already uploaded is kept."""
    if shutil.disk_usage(get_settings().data_dir).free < get_settings().min_free_bytes:
        raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, "Server storage is almost full")
    existing = db.scalar(
        select(Backup)
        .where(Backup.device_id == device.id, Backup.status.in_(OPEN_BACKUP_STATUSES))
        .with_for_update()
    )
    if existing is not None:
        if existing.status != BackupStatus.UPLOADING:
            raise HTTPException(status.HTTP_409_CONFLICT, "The previous backup is still being processed")
        existing.status, existing.finished_at = BackupStatus.ABORTED, utcnow()
        existing.error = "interrotto e ripreso con un nuovo backup"
        db.flush()
    backup = Backup(
        device_id=device.id, trigger=body.trigger, categories=[c.model_dump() for c in body.categories]
    )
    db.add(backup)
    try:
        db.commit()
    except IntegrityError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Another backup is being started") from exc
    events.publish("backup", user_id=device.owner_id, id=backup.id, device_id=device.id, status="uploading")
    return {
        "backup_id": backup.id,
        "max_chunk_bytes": get_settings().max_chunk_bytes,
        "checkpoint_bytes": store.checkpoint_bytes(),
    }


def _stored_shas(db: Session, device_id: uuid.UUID, shas: set[str]) -> set[str]:
    """Content already in the repository: every file version kept has at least one published backup."""
    return set(
        db.scalars(
            select(FileVersion.sha256).where(
                FileVersion.device_id == device_id, any_of(FileVersion.sha256, shas, String)
            )
        )
    )


def _received(device_id: uuid.UUID, sha256: str, size: int) -> int:
    if store.blob_path(device_id, sha256).exists():
        return size
    try:
        return store.partial_path(device_id, sha256).stat().st_size
    except FileNotFoundError:
        return 0


@router.post("/backups/{backup_id}/entries")
def add_entries(backup_id: uuid.UUID, body: EntriesBody, device: ApprovedDevice, db: Db) -> dict[str, Any]:
    """Announce files. The answer lists the content to upload, with the bytes already received."""
    backup = _open_backup(db, device, backup_id)
    included = {item["category"] for item in backup.categories if item["included"]}
    for entry in body.entries:
        if entry.category not in included:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{entry.category} is not included")
        if entry.size > get_settings().max_file_bytes:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{entry.path} is too large")
    rows = {entry.path: {"backup_id": backup.id, **entry.model_dump()} for entry in body.entries}
    if rows:
        statement = pg_insert(PendingEntry).values(list(rows.values()))
        fields = ("category", "sha256", "size", "mtime_ms")
        db.execute(
            statement.on_conflict_do_update(
                index_elements=["backup_id", "path"],
                set_={name: statement.excluded[name] for name in fields},
            )
        )
        # Counted on the fly: an exact count at every batch would be quadratic.
        backup.file_count += len(rows)
        if backup.file_count > get_settings().max_entries_per_backup:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Too many files in one backup")
    sizes = {entry.sha256: entry.size for entry in body.entries}
    needed = set(sizes) - _stored_shas(db, device.id, set(sizes))
    waiting = {sha for sha in needed if store.blob_path(device.id, sha).exists()}
    uploads = [
        {"sha256": sha, "offset": _received(device.id, sha, sizes[sha])} for sha in sorted(needed - waiting)
    ]
    db.commit()
    # Received during an interrupted backup: it counts towards the next checkpoint.
    return {"uploads": uploads, "waiting_bytes": sum(sizes[sha] for sha in waiting)}


def _expected_size(db: Session, device: Device, backup_id: uuid.UUID, sha256: str) -> int:
    _open_backup(db, device, backup_id)
    size = db.scalar(
        select(PendingEntry.size)
        .where(PendingEntry.backup_id == backup_id, PendingEntry.sha256 == sha256)
        .limit(1)
    )
    if size is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Content was not announced")
    db.commit()
    return size


@router.get("/backups/{backup_id}/content/{sha256}")
def upload_state(
    backup_id: uuid.UUID, sha256: schemas.Sha256, device: ApprovedDevice, db: Db
) -> dict[str, int]:
    size = _expected_size(db, device, backup_id, sha256)
    return {"offset": _received(device.id, sha256, size), "size": size}


def _refuse_when_full(size: int) -> None:
    # The database may be on the same disk: stop while there is still room for it.
    if shutil.disk_usage(get_settings().staging).free - size < get_settings().min_free_bytes // 2:
        raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, "Server storage is almost full")


def _append_chunk(device_id: uuid.UUID, sha256: str, size: int, offset: int, chunk: bytes) -> dict[str, Any]:
    blob, partial = store.blob_path(device_id, sha256), store.partial_path(device_id, sha256)
    if blob.exists():
        return {"offset": size, "complete": True}
    partial.parent.mkdir(parents=True, exist_ok=True)
    _refuse_when_full(len(chunk))
    descriptor = os.open(partial, os.O_RDWR | os.O_CREAT, 0o600)
    with os.fdopen(descriptor, "r+b") as output:
        received = output.seek(0, os.SEEK_END)
        if offset != received:
            # Also reached when a response was lost: the phone resumes from the offset given here.
            raise HTTPException(status.HTTP_409_CONFLICT, {"message": "Wrong offset", "offset": received})
        if received + len(chunk) > size:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "More bytes than announced")
        output.write(chunk)
        output.flush()
        os.fsync(output.fileno())
    received += len(chunk)
    if received < size:
        return {"offset": received, "complete": False}
    if store.hash_file(partial) != sha256:
        partial.unlink()
        # Usually the file changed on the phone while it was being read.
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Content does not match its SHA-256")
    os.replace(partial, blob)
    return {"offset": size, "complete": True}


# Serializes the chunks of one content, while different contents of a phone arrive together. The set is fixed,
# so that it does not grow with the files. The API runs as a single process, see backend/Dockerfile.
_upload_locks = [asyncio.Lock() for _ in range(256)]


@router.put("/backups/{backup_id}/content/{sha256}")
async def upload_chunk(
    backup_id: uuid.UUID,
    sha256: schemas.Sha256,
    request: Request,
    device: ApprovedDevice,
    db: Db,
    offset: Annotated[int, Query(ge=0)],
    x_chunk_sha256: Annotated[schemas.Sha256, Header()],
) -> dict[str, Any]:
    size = await run_in_threadpool(_expected_size, db, device, backup_id, sha256)
    limit = get_settings().max_chunk_bytes
    chunk = bytearray()
    async for part in request.stream():
        chunk += part
        if len(chunk) > limit:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"Chunks are limited to {limit} bytes")
    if hashlib.sha256(chunk).hexdigest() != x_chunk_sha256:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Chunk was damaged in transit")
    async with _upload_locks[int(sha256[:2], 16)]:
        result = await run_in_threadpool(_append_chunk, device.id, sha256, size, offset, bytes(chunk))
        await run_in_threadpool(_count_bytes, db, backup_id, len(chunk))
    return result


def _count_bytes(db: Session, backup_id: uuid.UUID, count: int) -> None:
    db.execute(
        update(Backup)
        .where(Backup.id == backup_id)
        .values(uploaded_bytes=Backup.uploaded_bytes + count, last_activity_at=utcnow()),
        execution_options={"synchronize_session": False},
    )
    db.commit()


def _complete_partial(db: Session, backup: Backup, entries: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Leave out what was announced but not sent, and keep the previous backup's files not seen yet."""
    shas = {sha for _, sha in entries}
    absent = {sha for sha in shas if not store.blob_path(backup.device_id, sha).exists()}
    absent -= _stored_shas(db, backup.device_id, absent) if absent else set()
    unsent = {path for path, sha in entries if sha in absent}
    db.execute(
        delete(PendingEntry).where(
            PendingEntry.backup_id == backup.id, any_of(PendingEntry.path, unsent, String)
        )
    )
    files = {path: sha for path, sha in entries if path not in unsent}
    if len(files) == 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "Nothing to archive yet")
    folders = _folders(files)
    earlier = [
        version
        for path, version in snapshot.current_versions(db, backup.device_id).items()
        # A name can turn from file into folder, or the reverse.
        if path not in files and path not in folders and _folders([path]).isdisjoint(files)
    ]
    fields = ("path", "category", "sha256", "size", "mtime_ms")
    if earlier:
        db.execute(
            insert(PendingEntry),
            [{"backup_id": backup.id, **{name: getattr(v, name) for name in fields}} for v in earlier],
        )
    backup.partial = True
    return [*files.items(), *((version.path, version.sha256) for version in earlier)]


def _folders(paths: Iterable[str]) -> set[str]:
    return {path.rsplit("/", depth)[0] for path in paths for depth in range(1, path.count("/") + 1)}


@router.post("/backups/{backup_id}/commit", status_code=202)
def commit_backup(backup_id: uuid.UUID, body: CommitBody, device: ApprovedDevice, db: Db) -> dict[str, Any]:
    """Close the upload. The backup becomes visible only once its snapshot is complete and verified."""
    backup = _open_backup(db, device, backup_id)
    # Files that became unreadable after they were announced are reported as errors and left out.
    unreadable = {error.path for error in body.errors}
    db.execute(
        delete(PendingEntry).where(
            PendingEntry.backup_id == backup.id, any_of(PendingEntry.path, unreadable, String)
        )
    )
    rows = db.execute(
        select(PendingEntry.path, PendingEntry.sha256).where(PendingEntry.backup_id == backup.id)
    )
    entries = [(path, sha) for path, sha in rows]
    if body.partial:
        entries = _complete_partial(db, backup, entries)
    elif len(entries) != body.file_count:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"{len(entries)} files announced, {body.file_count} expected"
        )
    files = {path for path, _ in entries}
    if clash := files & _folders(files):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"{min(clash)} is both a file and a folder"
        )
    shas = {sha for _, sha in entries}
    absent = {sha for sha in shas if not store.blob_path(device.id, sha).exists()}
    missing = sorted(absent - _stored_shas(db, device.id, absent)) if absent else []
    if missing:
        raise HTTPException(
            status.HTTP_409_CONFLICT, {"message": "Content still to be uploaded", "missing": missing[:1000]}
        )
    backup.client_errors = [error.model_dump() for error in body.errors]
    backup.file_count = len(entries)
    backup.status, backup.committed_at = BackupStatus.QUEUED, utcnow()
    enqueue(db, "finalize_backup", device.id, max_attempts=3, backup_id=str(backup.id))
    db.commit()
    events.publish("backup", user_id=device.owner_id, id=backup.id, device_id=device.id, status="queued")
    return {"backup_id": backup.id, "status": backup.status}


@router.post("/backups/{backup_id}/abort", status_code=204)
def abort_backup(backup_id: uuid.UUID, device: ApprovedDevice, db: Db) -> None:
    backup = _open_backup(db, device, backup_id)
    backup.status, backup.finished_at = BackupStatus.ABORTED, utcnow()
    backup.error = "annullato dal telefono"
    db.commit()


@router.get("/backups/{backup_id}")
def backup_state(backup_id: uuid.UUID, device: ApprovedDevice, db: Db) -> dict[str, Any]:
    backup = db.scalar(select(Backup).where(Backup.id == backup_id, Backup.device_id == device.id))
    if backup is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Backup not found")
    return {"backup_id": backup.id, "status": backup.status, "error": backup.error}


# --- restore -----------------------------------------------------------------------------------------


def _own_restore(
    db: Session, device: Device, restore_id: uuid.UUID, *states: str, lock: bool = False
) -> RestoreRequest:
    query = select(RestoreRequest).where(
        RestoreRequest.id == restore_id, RestoreRequest.target_device_id == device.id
    )
    restore = db.scalar(query.with_for_update() if lock else query)
    if restore is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Restore not found")
    if restore.status not in (states or ("pending", "running")):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Restore is {restore.status}")
    return restore


@router.get("/restores/{restore_id}")
def restore_plan(restore_id: uuid.UUID, device: ApprovedDevice, db: Db) -> dict[str, Any]:
    restore = _own_restore(db, device, restore_id)
    backup = db.get_one(Backup, restore.backup_id)
    files = selected_files(db, backup, restore.paths)
    # The copy in the backup comes first when the same application was chosen both ways.
    copied = {file.path.split("/")[1] for file in files if file.path.startswith("apks/")}
    apps = [app for app in play_store_apps(db, backup, restore.paths) if app["package"] not in copied]
    restore.status = "running"
    db.commit()
    return {
        "id": restore.id,
        "conflict_policy": restore.conflict_policy,
        "total_bytes": sum(file.size for file in files),
        "files": [schemas.FileResponse.model_validate(file).model_dump() for file in files],
        "play_apps": apps,
    }


@router.get("/restores/{restore_id}/files/{version_id}")
def restore_file(restore_id: uuid.UUID, version_id: int, device: ApprovedDevice, db: Db) -> FileDownload:
    restore = _own_restore(db, device, restore_id)
    backup = db.get_one(Backup, restore.backup_id)
    files = selected_files(db, backup, restore.paths)
    position = next((index for index, file in enumerate(files) if file.id == version_id), None)
    if position is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File is not part of this restore")
    version = files[position]
    if not store.is_cached(version):
        store.prefetch(db, files[position : position + 100])  # Phones ask for the files in order.
    return FileDownload(store.materialize(db, version), media_type="application/octet-stream")


@router.post("/restores/{restore_id}/report", status_code=204)
def restore_report(restore_id: uuid.UUID, body: RestoreReportBody, device: ApprovedDevice, db: Db) -> None:
    restore = _own_restore(db, device, restore_id)
    restore.report = body.model_dump()
    restore.status = "completed" if not body.failed else "partial"
    restore.finished_at = utcnow()
    text = f"{body.restored} ripristinati, {body.skipped} saltati, {len(body.failed)} non riusciti."
    if any(app.state == "waiting" for app in body.apps) or (
        body.messages and body.messages.state == "waiting"
    ):
        text += " Le app e i messaggi attendono una conferma sul telefono."
    notify(
        db, "restore_completed", f"Ripristino su {device.name} terminato", body=text,
        severity="warning" if body.failed else "info", user_id=device.owner_id, device_id=device.id,
    )  # fmt: skip
    db.commit()


@router.post("/restores/{restore_id}/items", status_code=204)
def restore_items(restore_id: uuid.UUID, body: RestoreItemsBody, device: ApprovedDevice, db: Db) -> None:
    """Outcome of what was waiting for the person, sent as it happens: only what is named changes."""
    restore = _own_restore(db, device, restore_id, "completed", "partial", lock=True)
    report = dict(restore.report or {})
    apps = {app["package"]: app for app in report.get("apps", [])}
    apps |= {app.package: app.model_dump() for app in body.apps if app.package in apps}
    report["apps"] = list(apps.values())
    if body.messages and report.get("messages"):
        report["messages"] = body.messages.model_dump()
    restore.report = report
    db.commit()
