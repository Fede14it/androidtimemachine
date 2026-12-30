import json
import uuid
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from atm import sessions
from atm.api import schemas
from atm.config import RetentionPolicy, get_settings
from atm.deps import Admin, CurrentUser, Db, OwnedDevice, ReadableDevice, Writer, audit, readable_devices
from atm.engine import snapshot
from atm.events import get_redis
from atm.models import (
    Backup,
    BackupStatus,
    Device,
    DeviceShare,
    DeviceStatus,
    Enrollment,
    Repository,
    User,
    utcnow,
)
from atm.security import hash_token, new_token
from atm.worker.handlers import effective_retention
from atm.worker.queue import enqueue

router = APIRouter(prefix="/api/v1/devices", tags=["devices"])

# The companion reports every hour, and Android may delay it.
ONLINE_WINDOW = timedelta(hours=2)
WIRELESS_PAIRING_SECONDS = 300


class DeviceDetail(schemas.DeviceResponse):
    owned: bool
    online: bool
    policy: schemas.BackupPolicy
    retention: schemas.RetentionBody
    retention_is_default: bool
    backup_count: int
    last_backup: schemas.BackupResponse | None
    repository: dict[str, Any] | None


class DeviceUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    policy: schemas.BackupPolicy | None = None
    retention: schemas.RetentionBody | None = None
    reset_retention: bool = False


class EnrollmentResponse(BaseModel):
    id: uuid.UUID
    expires_at: Any
    # Content of the QR code, also usable by hand.
    server_url: str
    token: str
    qr_payload: str


class WirelessPairing(BaseModel):
    device_id: uuid.UUID
    device_name: str
    qr_payload: str


def wireless_pairing_key(device_id: uuid.UUID) -> str:
    return f"atm:wireless:{device_id}"


def is_online(device: Device) -> bool:
    return bool(device.last_seen_at and utcnow() - device.last_seen_at < ONLINE_WINDOW)


def _detail(db: Session, device: Device, user: User) -> DeviceDetail:
    repository = db.scalar(select(Repository).where(Repository.device_id == device.id))
    latest = snapshot.latest_published(db, device.id)
    count = db.scalar(
        select(func.count()).select_from(Backup).where(
            Backup.device_id == device.id, Backup.status == BackupStatus.PUBLISHED
        )
    )  # fmt: skip
    return DeviceDetail(
        **schemas.DeviceResponse.model_validate(device).model_dump(),
        owned=device.owner_id == user.id,
        online=is_online(device),
        policy=schemas.BackupPolicy(**device.policy),
        retention=schemas.RetentionBody(**effective_retention(device).model_dump()),
        retention_is_default=device.retention is None,
        backup_count=count or 0,
        last_backup=schemas.BackupResponse.model_validate(latest) if latest else None,
        repository={
            "physical_bytes": repository.physical_bytes,
            "uncompressed_bytes": repository.uncompressed_bytes,
            "integrity": repository.integrity,
            "integrity_detail": repository.integrity_detail,
            "last_check_at": repository.last_check_at,
            "last_prune_at": repository.last_prune_at,
        }
        if repository
        else None,
    )


@router.get("")
def list_devices(user: CurrentUser, db: Db) -> list[DeviceDetail]:
    rows = db.scalars(select(Device).where(readable_devices(user)).order_by(Device.name))
    return [_detail(db, device, user) for device in rows]


@router.get("/all")
def list_all_devices(user: Admin, db: Db) -> list[dict[str, Any]]:
    """Administrative list of every user's devices, without access to their content."""
    rows = db.execute(select(Device, User.username).join(User, User.id == Device.owner_id))
    return [
        {"owner": owner, **schemas.DeviceResponse.model_validate(device).model_dump()}
        for device, owner in rows
    ]


@router.post("/enrollments", status_code=201)
def create_enrollment(request: Request, user: Writer, db: Db) -> EnrollmentResponse:
    """Create a single-use registration code, to be shown as a QR code."""
    settings = get_settings()
    token = new_token()
    enrollment = Enrollment(
        user_id=user.id,
        token_hash=hash_token(token),
        expires_at=utcnow() + timedelta(minutes=settings.enrollment_minutes),
    )
    db.add(enrollment)
    db.flush()
    audit(db, request, user.username, "enrollment_created", enrollment.id)
    db.commit()
    return EnrollmentResponse(
        id=enrollment.id,
        expires_at=enrollment.expires_at,
        server_url=settings.public_url,
        token=token,
        qr_payload=json.dumps({"v": 1, "url": settings.public_url, "token": token}, separators=(",", ":")),
    )


@router.get("/enrollments/{enrollment_id}")
def enrollment_state(enrollment_id: uuid.UUID, user: CurrentUser, db: Db) -> dict[str, Any]:
    enrollment = db.get(Enrollment, enrollment_id)
    if enrollment is None or enrollment.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Registration not found")
    return {"used": enrollment.used_at is not None, "device_id": enrollment.device_id}


@router.get("/wireless-pairings")
def list_wireless_pairings(user: Writer, db: Db) -> list[WirelessPairing]:
    """QR codes that the user's phones ask to show. Reading one gives control of the phone: only the owner."""
    owned = select(Device).where(Device.owner_id == user.id, Device.status == DeviceStatus.APPROVED)
    devices = db.scalars(owned.order_by(Device.name)).all()
    if not devices:
        return []
    payloads = get_redis().mget([wireless_pairing_key(device.id) for device in devices])
    return [
        WirelessPairing(device_id=device.id, device_name=device.name, qr_payload=json.loads(payload))
        for device, payload in zip(devices, payloads, strict=True)
        if payload
    ]


@router.get("/{device_id}")
def get_device(device: ReadableDevice, user: CurrentUser, db: Db) -> DeviceDetail:
    return _detail(db, device, user)


@router.patch("/{device_id}")
def update_device(
    body: DeviceUpdate, device: OwnedDevice, request: Request, user: CurrentUser, db: Db
) -> DeviceDetail:
    if body.name is not None:
        device.name = body.name
    if body.policy is not None:
        device.policy = body.policy.model_dump()
    if body.reset_retention:
        device.retention = None
    elif body.retention is not None:
        device.retention = RetentionPolicy(**body.retention.model_dump()).model_dump()
    audit(
        db, request, user.username, "device_updated", device.id,
        **body.model_dump(exclude_none=True, exclude_defaults=True),
    )  # fmt: skip
    db.commit()
    return _detail(db, device, user)


@router.post("/{device_id}/approve")
def approve_device(device: OwnedDevice, request: Request, user: CurrentUser, db: Db) -> DeviceDetail:
    if device.status != DeviceStatus.PENDING:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Device is {device.status}")
    device.status = DeviceStatus.APPROVED
    audit(db, request, user.username, "device_approved", device.id)
    db.commit()
    return _detail(db, device, user)


def _revoke(db: Session, request: Request, user: User, device: Device) -> None:
    device.status = DeviceStatus.REVOKED
    sessions.revoke_all(db, device_id=device.id)
    audit(db, request, user.username, "device_revoked", device.id)
    db.commit()


@router.post("/{device_id}/revoke", status_code=204)
def revoke_device(device: OwnedDevice, request: Request, user: CurrentUser, db: Db) -> None:
    """Cut a phone off at once. Its backups stay available."""
    _revoke(db, request, user, device)


@router.post("/{device_id}/admin-revoke", status_code=204)
def admin_revoke_device(device_id: uuid.UUID, request: Request, user: Admin, db: Db) -> None:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Device not found")
    _revoke(db, request, user, device)


@router.post("/{device_id}/check", status_code=202)
def check_device_repository(device: OwnedDevice, db: Db, full: bool = False) -> dict[str, bool]:
    job = enqueue(db, "check_repository", device.id, unique=True, read_data_subset="100%" if full else "5%")
    db.commit()
    return {"queued": job is not None}


@router.post("/{device_id}/prune", status_code=202)
def prune_device_repository(device: OwnedDevice, db: Db) -> dict[str, bool]:
    job = enqueue(db, "prune_repository", device.id, unique=True)
    db.commit()
    return {"queued": job is not None}


@router.get("/{device_id}/shares")
def list_shares(device: OwnedDevice, db: Db) -> list[dict[str, Any]]:
    rows = db.execute(
        select(User.id, User.username).join(DeviceShare).where(DeviceShare.device_id == device.id)
    )
    return [{"user_id": user_id, "username": username} for user_id, username in rows]


class ShareBody(BaseModel):
    username: str = Field(max_length=150)


@router.post("/{device_id}/shares", status_code=204)
def add_share(body: ShareBody, device: OwnedDevice, request: Request, user: CurrentUser, db: Db) -> None:
    target = db.scalar(select(User).where(User.username == body.username, User.active))
    if target is None or target.id == user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    db.merge(DeviceShare(device_id=device.id, user_id=target.id))
    audit(db, request, user.username, "device_shared", device.id, with_user=target.username)
    db.commit()


@router.delete("/{device_id}/shares/{user_id}", status_code=204)
def remove_share(
    user_id: uuid.UUID, device: OwnedDevice, request: Request, user: CurrentUser, db: Db
) -> None:
    share = db.get(DeviceShare, (device.id, user_id))
    if share:
        db.delete(share)
        audit(db, request, user.username, "device_unshared", device.id, with_user=str(user_id))
        db.commit()
