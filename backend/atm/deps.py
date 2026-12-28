"""Authentication and authorization dependencies."""

import uuid
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from atm.db import get_db
from atm.models import (
    AuditEvent,
    Backup,
    BackupStatus,
    Device,
    DeviceShare,
    DeviceStatus,
    FileVersion,
    Role,
    User,
)
from atm.security import decode_jwt

Db = Annotated[Session, Depends(get_db)]
_bearer = HTTPBearer(auto_error=False)
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]


def _unauthorized() -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED, "Not authenticated", headers={"WWW-Authenticate": "Bearer"}
    )


def user_from_token(db: Session, token: str) -> User | None:
    claims = decode_jwt("user", token)
    user = db.get(User, uuid.UUID(claims["sub"])) if claims else None
    return user if user and user.active else None


RECOVERY_READS = ("zip-ticket", "contacts", "calls", "messages", "apps")


def _recovery_user(db: Session, request: Request, token: str) -> User | None:
    """A virtual phone is filled with a token that reads the content of one backup and nothing else."""
    claims = decode_jwt("recovery", token)
    if claims is None or request.path_params.get("backup_id") != claims["backup"]:
        return None
    if request.url.path.partition(f"/backups/{claims['backup']}/")[2].split("/")[0] not in RECOVERY_READS:
        return None
    user = db.get(User, uuid.UUID(claims["sub"]))
    return user if user and user.active else None


def current_user(request: Request, credentials: Credentials, db: Db) -> User:
    token = credentials.credentials if credentials else ""
    user = user_from_token(db, token) or _recovery_user(db, request, token)
    if user is None:
        raise _unauthorized()
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def writer(user: CurrentUser) -> User:
    if user.role == Role.READONLY:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Read-only account")
    return user


def admin(user: CurrentUser) -> User:
    if user.role != Role.ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator role required")
    return user


Writer = Annotated[User, Depends(writer)]
Admin = Annotated[User, Depends(admin)]


def enrolled_device(credentials: Credentials, db: Db) -> Device:
    """Any device that is not revoked, including one still waiting for approval."""
    claims = decode_jwt("device", credentials.credentials) if credentials else None
    device = db.get(Device, uuid.UUID(claims["sub"])) if claims else None
    if device is None or device.status == DeviceStatus.REVOKED:
        raise _unauthorized()
    return device


def approved_device(device: Annotated[Device, Depends(enrolled_device)]) -> Device:
    if device.status != DeviceStatus.APPROVED:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Device is waiting for approval")
    return device


EnrolledDevice = Annotated[Device, Depends(enrolled_device)]
ApprovedDevice = Annotated[Device, Depends(approved_device)]


# --- data access -------------------------------------------------------------------------------------
# Backup content is private to the device's owner and to those it is shared with. Administrators manage
# devices but do not read other people's data. A resource out of reach answers 404, not 403.


def readable_devices(user: User) -> Any:
    shared = select(DeviceShare.device_id).where(DeviceShare.user_id == user.id)
    return or_(Device.owner_id == user.id, Device.id.in_(shared))


def _readable_device(device_id: uuid.UUID, user: CurrentUser, db: Db) -> Device:
    device = db.scalar(select(Device).where(Device.id == device_id, readable_devices(user)))
    if device is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Device not found")
    return device


def _owned_device(device_id: uuid.UUID, user: Writer, db: Db) -> Device:
    device = db.scalar(select(Device).where(Device.id == device_id, Device.owner_id == user.id))
    if device is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Device not found")
    return device


def _readable_backup(backup_id: uuid.UUID, user: CurrentUser, db: Db) -> Backup:
    backup = db.scalar(select(Backup).join(Device).where(Backup.id == backup_id, readable_devices(user)))
    if backup is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Backup not found")
    return backup


def _published_backup(backup: Annotated[Backup, Depends(_readable_backup)]) -> Backup:
    if backup.status != BackupStatus.PUBLISHED:
        raise HTTPException(status.HTTP_409_CONFLICT, "Backup has no available content")
    return backup


def _other_backup(
    other_id: uuid.UUID, backup: Annotated[Backup, Depends(_published_backup)], db: Db
) -> Backup:
    """The second backup of a comparison: another published one of the same phone."""
    other = db.scalar(
        select(Backup).where(
            Backup.id == other_id,
            Backup.device_id == backup.device_id,
            Backup.status == BackupStatus.PUBLISHED,
        )
    )
    if other is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Backup to compare not found")
    return other


def _owned_backup(backup_id: uuid.UUID, user: Writer, db: Db) -> Backup:
    backup = db.scalar(select(Backup).join(Device).where(Backup.id == backup_id, Device.owner_id == user.id))
    if backup is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Backup not found")
    return backup


def _readable_version(version_id: int, user: CurrentUser, db: Db) -> FileVersion:
    version = db.scalar(
        select(FileVersion)
        .join(Device, Device.id == FileVersion.device_id)
        .where(FileVersion.id == version_id, readable_devices(user))
    )
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    return version


ReadableDevice = Annotated[Device, Depends(_readable_device)]
OwnedDevice = Annotated[Device, Depends(_owned_device)]
ReadableBackup = Annotated[Backup, Depends(_readable_backup)]
PublishedBackup = Annotated[Backup, Depends(_published_backup)]
OtherBackup = Annotated[Backup, Depends(_other_backup)]
OwnedBackup = Annotated[Backup, Depends(_owned_backup)]
ReadableVersion = Annotated[FileVersion, Depends(_readable_version)]


def client_ip(request: Request) -> str:
    # uvicorn resolves X-Forwarded-For, and only when it comes from a trusted proxy.
    return request.client.host if request.client else "unknown"


def audit(
    db: Session, request: Request, actor: str, action: str, target: object = None, **detail: Any
) -> None:
    db.add(
        AuditEvent(
            actor=actor,
            action=action,
            target=str(target) if target is not None else None,
            ip=client_ip(request),
            detail=detail,
        )
    )
