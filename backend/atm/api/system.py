"""Dashboard figures, storage, jobs, notifications, users, audit log and live events."""

import asyncio
import json
import shutil
import uuid
from datetime import timedelta
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

import anyio
import redis.asyncio
from fastapi import APIRouter, HTTPException, Query, Request, WebSocket, WebSocketDisconnect, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_, select, update

from atm import app_release, sessions
from atm.api import schemas
from atm.api.devices import ONLINE_WINDOW
from atm.config import get_settings
from atm.db import session_scope
from atm.deps import Admin, CurrentUser, Db, audit, readable_devices, user_from_token
from atm.events import CHANNEL
from atm.models import (
    AuditEvent,
    Backup,
    BackupStatus,
    Device,
    DeviceStatus,
    Job,
    Notification,
    NotificationChannel,
    Repository,
    Role,
    User,
    utcnow,
)
from atm.notify import notify
from atm.security import encrypt_secret, hash_password

router = APIRouter(prefix="/api/v1", tags=["system"])


# --- companion ---------------------------------------------------------------------------------------


@router.get("/app")
def companion_release(_: CurrentUser) -> app_release.AppRelease | None:
    """The version of the app that the phones are offered."""
    return app_release.current()


# Open to everybody: a new phone has no account yet, and the package holds nothing private.
@router.get("/app/android-time-machine.apk")
def companion_package() -> FileResponse:
    release = app_release.current()
    if release is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No app release on this server")
    return FileResponse(
        app_release.package_path(release),
        media_type="application/vnd.android.package-archive",
        filename=f"android-time-machine-{release.version_name}.apk",
        headers={"X-Content-SHA256": release.sha256},
    )


# --- dashboard ---------------------------------------------------------------------------------------


@router.get("/overview")
def overview(user: CurrentUser, db: Db) -> dict[str, Any]:
    devices = list(db.scalars(select(Device).where(readable_devices(user))))
    ids = [device.id for device in devices]
    approved = [device for device in devices if device.status == DeviceStatus.APPROVED]
    published = (Backup.device_id.in_(ids), Backup.status == BackupStatus.PUBLISHED)
    logical, versions = db.execute(
        select(func.coalesce(func.sum(Backup.logical_bytes), 0), func.count()).where(*published)
    ).one()
    physical, uncompressed = db.execute(
        select(
            func.coalesce(func.sum(Repository.physical_bytes), 0),
            func.coalesce(func.sum(Repository.uncompressed_bytes), 0),
        ).where(Repository.device_id.in_(ids))
    ).one()
    last = db.scalar(select(Backup).where(*published).order_by(Backup.finished_at.desc()).limit(1))
    now = utcnow()
    failed = db.scalar(
        select(func.count()).select_from(Backup).where(
            Backup.device_id.in_(ids), Backup.status == BackupStatus.FAILED,
            Backup.started_at > now - timedelta(days=30),
        )
    )  # fmt: skip
    history = db.scalars(
        select(Backup)
        .where(
            Backup.device_id.in_(ids),
            Backup.status.in_([BackupStatus.PUBLISHED, BackupStatus.EXPIRED]),
            Backup.started_at > now - timedelta(days=30),
        )
        .order_by(Backup.started_at)
    )
    integrity = {
        state: count
        for state, count in db.execute(
            select(Backup.integrity, func.count()).where(*published).group_by(Backup.integrity)
        )
    }
    return {
        "devices": {
            "total": len(devices),
            "pending": sum(device.status == DeviceStatus.PENDING for device in devices),
            "online": sum(
                bool(device.last_seen_at and now - device.last_seen_at < ONLINE_WINDOW) for device in approved
            ),
        },
        "last_backup": schemas.BackupResponse.model_validate(last) if last else None,
        # What the phones estimate. Android may run the backup later.
        "next_backup_at": min((d.next_backup_at for d in approved if d.next_backup_at), default=None),
        "versions": versions,
        "failed_last_30_days": failed or 0,
        "storage": {
            "logical_bytes": int(logical),
            "physical_bytes": int(physical),
            "uncompressed_bytes": int(uncompressed),
            # Deduplication removes logical minus uncompressed, compression the rest.
            "deduplicated_bytes": max(0, int(logical) - int(uncompressed)),
            "compression_ratio": round(int(uncompressed) / int(physical), 3) if physical else None,
        },
        "integrity": integrity,
        "history": [
            {
                "backup_id": backup.id,
                "device_id": backup.device_id,
                "at": backup.started_at,
                "uploaded_bytes": backup.uploaded_bytes,
                "stored_bytes": backup.stored_bytes,
                "upload_seconds": (
                    (backup.committed_at - backup.started_at).total_seconds() if backup.committed_at else None
                ),
            }
            for backup in history
        ],
    }


@router.get("/storage")
def storage(user: CurrentUser, db: Db) -> dict[str, Any]:
    disk = shutil.disk_usage(get_settings().data_dir)
    rows = db.execute(
        select(Device, Repository).join(Repository).where(readable_devices(user)).order_by(Device.name)
    ).all()
    logical: dict[uuid.UUID, int] = {
        device_id: int(total)
        for device_id, total in db.execute(
            select(Backup.device_id, func.sum(Backup.logical_bytes))
            .where(Backup.status == BackupStatus.PUBLISHED).group_by(Backup.device_id)
        )
    }  # fmt: skip
    return {
        "disk": {
            "total_bytes": disk.total,
            "free_bytes": disk.free,
            "low": disk.free < get_settings().min_free_bytes,
        },
        "repositories": [
            {
                "device_id": device.id,
                "device_name": device.name,
                "logical_bytes": logical.get(device.id, 0),
                "physical_bytes": repository.physical_bytes,
                "uncompressed_bytes": repository.uncompressed_bytes,
                "integrity": repository.integrity,
                "integrity_detail": repository.integrity_detail,
                "last_check_at": repository.last_check_at,
                "last_prune_at": repository.last_prune_at,
            }
            for device, repository in rows
        ],
    }


@router.get("/jobs")
def list_jobs(user: CurrentUser, db: Db, limit: int = Query(200, ge=1, le=1000)) -> list[schemas.JobResponse]:
    devices = select(Device.id).where(readable_devices(user))
    rows = db.scalars(
        select(Job).where(Job.device_id.in_(devices)).order_by(Job.created_at.desc()).limit(limit)
    )
    return [schemas.JobResponse.model_validate(row) for row in rows]


# --- notifications -----------------------------------------------------------------------------------


def _addressed_to(user: User) -> Any:
    own = Notification.user_id == user.id
    return or_(own, Notification.user_id.is_(None)) if user.role == Role.ADMIN else own


@router.get("/notifications")
def list_notifications(user: CurrentUser, db: Db, limit: int = Query(200, ge=1, le=1000)) -> dict[str, Any]:
    rows = db.scalars(
        select(Notification).where(_addressed_to(user)).order_by(Notification.created_at.desc()).limit(limit)
    )
    fields = ("id", "kind", "severity", "title", "body", "device_id", "created_at", "read_at")
    unread = select(func.count()).select_from(Notification).where(
        _addressed_to(user), Notification.read_at.is_(None)
    )  # fmt: skip
    return {
        "unread": db.scalar(unread) or 0,
        "items": [{field: getattr(row, field) for field in fields} for row in rows],
    }


@router.post("/notifications/read", status_code=204)
def mark_read(user: CurrentUser, db: Db) -> None:
    db.execute(
        update(Notification)
        .where(_addressed_to(user), Notification.read_at.is_(None))
        .values(read_at=utcnow()),
        execution_options={"synchronize_session": False},
    )
    db.commit()


class ChannelBody(BaseModel):
    kind: Literal["webhook", "telegram", "smtp"]
    name: str = Field(min_length=1, max_length=100)
    min_severity: Literal["info", "warning", "error"] = "info"
    config: dict[str, str | int | bool] = Field(max_length=20)

    @model_validator(mode="after")
    def _complete(self) -> "ChannelBody":
        required = {
            "webhook": {"url"},
            "telegram": {"bot_token", "chat_id"},
            "smtp": {"host", "sender", "recipient"},
        }[self.kind]
        if missing := required - self.config.keys():
            raise ValueError(f"missing settings: {', '.join(sorted(missing))}")
        if self.kind == "webhook" and urlsplit(str(self.config["url"])).scheme not in ("http", "https"):
            raise ValueError("url must be http or https")
        return self


# Channels make the server open connections to addresses of the user's choice, also inside the LAN,
# so only administrators may define them.
@router.get("/notification-channels")
def list_channels(user: Admin, db: Db) -> list[dict[str, Any]]:
    rows = db.scalars(select(NotificationChannel).where(NotificationChannel.user_id == user.id))
    fields = ("id", "kind", "name", "min_severity", "enabled", "last_error")
    return [{field: getattr(row, field) for field in fields} for row in rows]


@router.post("/notification-channels", status_code=201)
def add_channel(body: ChannelBody, request: Request, user: Admin, db: Db) -> dict[str, Any]:
    channel = NotificationChannel(
        user_id=user.id, kind=body.kind, name=body.name, min_severity=body.min_severity,
        config_encrypted=encrypt_secret(json.dumps(body.config)),
    )  # fmt: skip
    db.add(channel)
    audit(db, request, user.username, "channel_added", body.name, kind=body.kind)
    db.commit()
    return {"id": channel.id}


@router.delete("/notification-channels/{channel_id}", status_code=204)
def remove_channel(channel_id: uuid.UUID, request: Request, user: Admin, db: Db) -> None:
    channel = db.get(NotificationChannel, channel_id)
    if channel is None or channel.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Channel not found")
    audit(db, request, user.username, "channel_removed", channel.name)
    db.delete(channel)
    db.commit()


@router.post("/notifications/test", status_code=202)
def test_notification(user: Admin, db: Db) -> None:
    notify(
        db, "test", "Notifica di prova", body="I canali configurati funzionano.", severity="error",
        user_id=user.id,
    )  # fmt: skip
    db.commit()


# --- administration ----------------------------------------------------------------------------------


class UserBody(BaseModel):
    username: str = Field(min_length=1, max_length=150, pattern=r"^\S+$")
    password: str = Field(min_length=12, max_length=1024)
    role: Role = Role.USER


class UserUpdate(BaseModel):
    role: Role | None = None
    active: bool | None = None


def _user(row: User) -> dict[str, Any]:
    fields = ("id", "username", "email", "role", "active", "created_at")
    return {**{field: getattr(row, field) for field in fields}, "sso": row.oidc_subject is not None}


@router.get("/users")
def list_users(_: Admin, db: Db) -> list[dict[str, Any]]:
    return [_user(row) for row in db.scalars(select(User).order_by(User.username))]


@router.post("/users", status_code=201)
def create_user(body: UserBody, request: Request, user: Admin, db: Db) -> dict[str, Any]:
    if db.scalar(select(User.id).where(User.username == body.username)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Username already in use")
    created = User(username=body.username, password_hash=hash_password(body.password), role=body.role)
    db.add(created)
    audit(db, request, user.username, "user_created", body.username, role=body.role)
    db.commit()
    return _user(created)


@router.patch("/users/{user_id}")
def update_user(
    user_id: uuid.UUID, body: UserUpdate, request: Request, user: Admin, db: Db
) -> dict[str, Any]:
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if target.id == user.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "You cannot change your own role or state")
    if body.role is not None:
        target.role = body.role
    if body.active is not None:
        target.active = body.active
        if not body.active:
            sessions.revoke_all(db, user_id=target.id)
    audit(db, request, user.username, "user_updated", target.username, **body.model_dump(exclude_none=True))
    db.commit()
    return _user(target)


@router.get("/audit")
def audit_log(_: Admin, db: Db, limit: Annotated[int, Query(ge=1, le=1000)] = 200) -> list[dict[str, Any]]:
    rows = db.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit))
    fields = ("id", "at", "actor", "action", "target", "ip", "detail")
    return [{field: getattr(row, field) for field in fields} for row in rows]


# --- live events -------------------------------------------------------------------------------------


def _authenticate(token: str) -> tuple[uuid.UUID, str] | None:
    with session_scope() as db:
        user = user_from_token(db, token)
        return (user.id, user.role) if user else None


async def websocket_identity(socket: WebSocket) -> tuple[uuid.UUID, str] | None:
    """The first message must be the access token, which so stays out of URLs and proxy logs."""
    origin = socket.headers.get("origin")
    if origin and urlsplit(origin).netloc != urlsplit(get_settings().public_url).netloc:
        await socket.close(code=status.WS_1008_POLICY_VIOLATION)
        return None
    await socket.accept()
    try:
        token = await asyncio.wait_for(socket.receive_text(), timeout=10)
    except (TimeoutError, WebSocketDisconnect):
        return None
    identity = await run_in_threadpool(_authenticate, token)
    if identity is None:
        await socket.close(code=status.WS_1008_POLICY_VIOLATION)
    return identity


@router.websocket("/ws")
async def live_events(socket: WebSocket) -> None:
    identity = await websocket_identity(socket)
    if identity is None:
        return
    user_id, role = identity

    async def forward() -> None:
        client = redis.asyncio.Redis.from_url(get_settings().redis_url)
        try:
            async with client.pubsub() as channel:
                await channel.subscribe(CHANNEL)
                await socket.send_json({"kind": "ready"})
                async for message in channel.listen():
                    if message["type"] != "message":
                        continue
                    event = json.loads(message["data"])
                    owner = event.pop("user_id")
                    if owner == str(user_id) or (owner is None and role == Role.ADMIN):
                        await socket.send_json(event)
        finally:
            await client.aclose()

    disconnected = False
    # Bounded like the access token: the dashboard reconnects with a fresh one.
    with anyio.move_on_after(get_settings().access_token_minutes * 60):
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(forward)
            try:
                while True:
                    await socket.receive_text()
            except WebSocketDisconnect:
                disconnected = True
                tasks.cancel_scope.cancel()
    if not disconnected:
        await socket.close(code=status.WS_1001_GOING_AWAY)
