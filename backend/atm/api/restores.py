"""Guided restore of selected files to a phone."""

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from atm.api import schemas
from atm.api.data import load_inventory
from atm.deps import CurrentUser, Db, Writer, audit, readable_devices
from atm.engine.snapshot import versions_at
from atm.models import Backup, BackupStatus, Device, DeviceStatus, FileVersion, RestoreRequest, utcnow

router = APIRouter(prefix="/api/v1/restores", tags=["restores"])

PLAY = "play/"


class RestoreBody(BaseModel):
    backup_id: uuid.UUID
    target_device_id: uuid.UUID
    # Files or folders, for example "storage/DCIM" or "data/contacts/contacts.vcf". "play/<package>" is not a
    # file: it asks the phone to reinstall an application of the backup from the Play Store.
    paths: list[Annotated[str, Field(min_length=1, max_length=4000)]] = Field(min_length=1, max_length=1000)
    conflict_policy: schemas.ConflictPolicy = "rename"


def selected_files(db: Session, backup: Backup, paths: list[str]) -> list[FileVersion]:
    if backup.status != BackupStatus.PUBLISHED or backup.seq is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Backup has no available content")
    chosen = or_(
        *[
            or_(FileVersion.path == path, FileVersion.path.startswith(f"{path}/", autoescape=True))
            for path in (raw.strip("/") for raw in paths)
        ]
    )
    query = select(FileVersion).where(versions_at(backup.device_id, backup.seq), chosen)
    return list(db.scalars(query.order_by(FileVersion.path)))


def play_store_apps(db: Session, backup: Backup, paths: list[str]) -> list[dict[str, str]]:
    """Applications to reinstall from the Play Store, with the name they had on the phone."""
    names = dict.fromkeys(path.removeprefix(PLAY) for path in paths if path.startswith(PLAY))
    if not names:
        return []
    inventory, _ = load_inventory(db, backup)
    labels = {app["package"]: str(app.get("label") or app["package"]) for app in inventory or []}
    if unknown := [name for name in names if name not in labels]:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"The backup does not list this application: {unknown[0]}"
        )
    return [{"package": name, "label": labels[name]} for name in names]


@router.post("", status_code=201)
def create_restore(body: RestoreBody, request: Request, user: Writer, db: Db) -> schemas.RestoreResponse:
    backup = db.scalar(select(Backup).join(Device).where(Backup.id == body.backup_id, readable_devices(user)))
    target = db.scalar(select(Device).where(Device.id == body.target_device_id, Device.owner_id == user.id))
    if backup is None or target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Backup or target device not found")
    if target.status != DeviceStatus.APPROVED:
        raise HTTPException(status.HTTP_409_CONFLICT, "Target device is not approved")
    apps = play_store_apps(db, backup, body.paths)
    if not apps and not selected_files(db, backup, body.paths):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Nothing to restore in this selection")
    restore = RestoreRequest(
        backup_id=backup.id, target_device_id=target.id, created_by=user.id, paths=body.paths,
        conflict_policy=body.conflict_policy,
    )  # fmt: skip
    db.add(restore)
    db.flush()
    audit(db, request, user.username, "restore_requested", restore.id, target_device=str(target.id))
    db.commit()
    return schemas.RestoreResponse.model_validate(restore)


@router.get("")
def list_restores(user: CurrentUser, db: Db) -> list[schemas.RestoreResponse]:
    rows = db.scalars(
        select(RestoreRequest)
        .where(RestoreRequest.created_by == user.id)
        .order_by(RestoreRequest.created_at.desc())
        .limit(200)
    )
    return [schemas.RestoreResponse.model_validate(row) for row in rows]


@router.post("/{restore_id}/cancel", status_code=204)
def cancel_restore(restore_id: uuid.UUID, user: Writer, db: Db) -> None:
    restore = db.scalar(
        select(RestoreRequest).where(RestoreRequest.id == restore_id, RestoreRequest.created_by == user.id)
    )
    if restore is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Restore not found")
    if restore.status in ("pending", "running"):
        restore.status, restore.finished_at = "cancelled", utcnow()
        db.commit()
