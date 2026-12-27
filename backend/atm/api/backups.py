import json
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import select

from atm.api import schemas
from atm.deps import CurrentUser, Db, OwnedBackup, PublishedBackup, ReadableBackup, audit, readable_devices
from atm.engine import paths, store
from atm.engine.snapshot import versions_at
from atm.models import Backup, BackupStatus, Device, FileVersion
from atm.worker.queue import enqueue

router = APIRouter(prefix="/api/v1/backups", tags=["backups"])


class ProtectBody(BaseModel):
    protected: bool


class DiffItem(BaseModel):
    path: str
    change: str
    renamed_from: str | None = None
    size: int
    previous_size: int | None = None


class DiffResponse(BaseModel):
    added: int
    modified: int
    deleted: int
    renamed: int
    items: list[DiffItem]
    truncated: bool
    apps_added: list[str]
    apps_removed: list[str]
    apps_updated: list[dict[str, str]]


@router.get("")
def list_backups(
    user: CurrentUser,
    db: Db,
    device_id: uuid.UUID | None = None,
    published_only: bool = False,
    limit: int = Query(500, ge=1, le=2000),
) -> list[schemas.BackupResponse]:
    query = select(Backup).join(Device).where(readable_devices(user))
    if device_id:
        query = query.where(Backup.device_id == device_id)
    if published_only:
        query = query.where(Backup.status == BackupStatus.PUBLISHED)
    rows = db.scalars(query.order_by(Backup.started_at.desc()).limit(limit))
    return [schemas.BackupResponse.model_validate(row) for row in rows]


@router.get("/{backup_id}")
def get_backup(backup: ReadableBackup) -> schemas.BackupResponse:
    return schemas.BackupResponse.model_validate(backup)


@router.put("/{backup_id}/protection")
def protect_backup(
    body: ProtectBody, backup: OwnedBackup, request: Request, user: CurrentUser, db: Db
) -> schemas.BackupResponse:
    if backup.status != BackupStatus.PUBLISHED:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a published backup can be protected")
    backup.protected = body.protected
    audit(db, request, user.username, "backup_protection", backup.id, protected=body.protected)
    db.commit()
    return schemas.BackupResponse.model_validate(backup)


@router.post("/{backup_id}/verify", status_code=202)
def verify(backup: OwnedBackup, db: Db) -> dict[str, bool]:
    if backup.status != BackupStatus.PUBLISHED:
        raise HTTPException(status.HTTP_409_CONFLICT, "Backup has no available content")
    job = enqueue(db, "verify_backup", backup.device_id, unique=True, backup_id=str(backup.id))
    db.commit()
    return {"queued": job is not None}


@router.delete("/{backup_id}", status_code=202)
def delete(backup: OwnedBackup, request: Request, user: CurrentUser, db: Db) -> dict[str, bool]:
    if backup.status != BackupStatus.PUBLISHED:
        raise HTTPException(status.HTTP_409_CONFLICT, "Backup has no available content")
    if backup.protected:
        raise HTTPException(status.HTTP_409_CONFLICT, "Backup is protected")
    job = enqueue(db, "delete_backup", backup.device_id, unique=True, backup_id=str(backup.id))
    audit(db, request, user.username, "backup_deleted", backup.id, seq=backup.seq)
    db.commit()
    return {"queued": job is not None}


def _apps(db: Db, version: FileVersion | None) -> dict[str, dict[str, Any]]:
    if version is None:
        return {}
    try:
        inventory = json.loads(store.materialize(db, version).read_bytes())
        return {app["package"]: app for app in inventory["apps"]}
    except (ValueError, KeyError, TypeError):
        return {}


@router.get("/{backup_id}/diff/{other_id}")
def compare(
    backup: PublishedBackup, other_id: uuid.UUID, user: CurrentUser, db: Db,
    limit: int = Query(1000, ge=1, le=10000),
) -> DiffResponse:  # fmt: skip
    """What changed going from `other_id` to `backup_id`."""
    other = db.scalar(
        select(Backup).where(
            Backup.id == other_id,
            Backup.device_id == backup.device_id,
            Backup.status == BackupStatus.PUBLISHED,
        )
    )
    if other is None or other.seq is None or backup.seq is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Backup to compare not found")

    def files(seq: int, not_in: int) -> dict[str, FileVersion]:
        # Rows valid in both backups are unchanged and need not be loaded.
        rows = db.scalars(
            select(FileVersion).where(
                versions_at(backup.device_id, seq), ~versions_at(backup.device_id, not_in)
            )
        )
        return {row.path: row for row in rows}

    after, before = files(backup.seq, other.seq), files(other.seq, backup.seq)
    gone = {path: row for path, row in before.items() if path not in after}
    by_sha: dict[str, list[str]] = {}
    for path, row in gone.items():
        by_sha.setdefault(row.sha256, []).append(path)
    items: list[DiffItem] = []
    for path, row in after.items():
        if path in before:
            if before[path].sha256 != row.sha256:
                items.append(
                    DiffItem(path=path, change="modified", size=row.size, previous_size=before[path].size)
                )
        elif by_sha.get(row.sha256):
            origin = by_sha[row.sha256].pop()
            del gone[origin]
            items.append(DiffItem(path=path, change="renamed", renamed_from=origin, size=row.size))
        else:
            items.append(DiffItem(path=path, change="added", size=row.size))
    items.extend(DiffItem(path=path, change="deleted", size=row.size) for path, row in gone.items())
    items.sort(key=lambda item: item.path)
    counts = {
        change: sum(item.change == change for item in items)
        for change in ("added", "modified", "deleted", "renamed")
    }
    new_apps, old_apps = _apps(db, after.get(paths.INVENTORY)), _apps(db, before.get(paths.INVENTORY))
    return DiffResponse(
        **counts,
        items=items[:limit],
        truncated=len(items) > limit,
        apps_added=sorted(new_apps.keys() - old_apps.keys()) if old_apps else [],
        apps_removed=sorted(old_apps.keys() - new_apps.keys()) if new_apps else [],
        apps_updated=[
            {
                "package": name,
                "from": str(old_apps[name].get("version_name")),
                "to": str(new_apps[name].get("version_name")),
            }
            for name in sorted(new_apps.keys() & old_apps.keys())
            if new_apps[name].get("version_code") != old_apps[name].get("version_code")
        ],
    )
