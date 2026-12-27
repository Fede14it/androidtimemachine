"""What each kind of job does."""

import hashlib
import json
import logging
import tarfile
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from atm import events
from atm.config import RetentionPolicy
from atm.db import session_scope
from atm.engine import paths, snapshot, store
from atm.engine.restic import READ_SIZE, ResticError
from atm.models import (
    Backup,
    BackupStatus,
    Device,
    FileVersion,
    Integrity,
    Job,
    Notification,
    NotificationChannel,
    Repository,
    utcnow,
)
from atm.notify import deliver, notify
from atm.worker.queue import FailureHook, Handler, PermanentError, enqueue

log = logging.getLogger(__name__)


def format_bytes(value: float) -> str:
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    index = 0
    while value >= 1024 and index < len(units) - 1:
        value /= 1024
        index += 1
    return f"{value:.{1 if index else 0}f} {units[index]}".replace(".", ",")


# --- backup ------------------------------------------------------------------------------------------


def finalize_backup(job: Job) -> dict[str, Any] | None:
    backup_id = uuid.UUID(job.payload["backup_id"])
    with session_scope() as db:
        backup = db.get_one(Backup, backup_id)
        if backup.status not in (BackupStatus.QUEUED, BackupStatus.PROCESSING):
            return {"skipped": backup.status}
        backup.status = BackupStatus.PROCESSING
    with session_scope() as db:
        backup = db.get_one(Backup, backup_id)
        previous_apps = _installed_apps(db, backup.device_id)
        snapshot.build_and_publish(db, backup)
        apps = _installed_apps(db, backup.device_id)
        if apps is not None and previous_apps is not None:
            backup.apps_added = sorted(apps - previous_apps)
            backup.apps_removed = sorted(previous_apps - apps)
        device = db.get_one(Device, backup.device_id)
        enqueue(db, "apply_retention", device.id, max_attempts=3, unique=True)
        if not backup.partial:
            _announce_backup(db, device, backup)
        device_id, owner_id, partial = device.id, device.owner_id, backup.partial
        archived = list(
            db.scalars(
                select(FileVersion.sha256).where(
                    FileVersion.device_id == device.id, FileVersion.first_seq == backup.seq
                )
            )
        )
        result = {"snapshot_id": backup.snapshot_id, "stored_bytes": backup.stored_bytes}
    if partial:
        # Anything else belongs to files that the phone is about to reach again, some half sent.
        store.discard_blobs(device_id, archived)
    else:
        store.clear_staging(device_id)
    events.publish("backup", user_id=owner_id, id=backup_id, device_id=device_id, status="published")
    return result


def _announce_backup(db: Session, device: Device, backup: Backup) -> None:
    problems = len(backup.client_errors)
    notify(
        db, "backup_completed", f"Backup di {device.name} completato",
        body=(
            f"{backup.file_count} file, {format_bytes(backup.logical_bytes)} logici, "
            f"{format_bytes(backup.stored_bytes)} nuovi archiviati."
            + (f" {problems} file non leggibili dal telefono." if problems else "")
        ),
        severity="warning" if problems else "info", user_id=device.owner_id, device_id=device.id,
    )  # fmt: skip


def finalize_failed(db: Session, job: Job) -> None:
    backup = db.get(Backup, uuid.UUID(job.payload["backup_id"]))
    if backup is None or backup.status == BackupStatus.PUBLISHED:
        return
    # Uploaded blobs stay in staging: the next backup reuses them.
    backup.status, backup.error, backup.finished_at = BackupStatus.FAILED, job.error, utcnow()
    device = db.get_one(Device, backup.device_id)
    notify(
        db, "backup_failed", f"Backup di {device.name} non riuscito", body=(job.error or "")[:500],
        severity="error", user_id=device.owner_id, device_id=device.id,
    )  # fmt: skip


def _installed_apps(db: Session, device_id: uuid.UUID) -> set[str] | None:
    version = db.scalar(
        select(FileVersion).where(
            FileVersion.device_id == device_id,
            FileVersion.path == paths.INVENTORY,
            FileVersion.last_seq.is_(None),
        )
    )
    if version is None:
        return None
    try:
        inventory = json.loads(store.materialize(db, version).read_bytes())
        return {app["package"] for app in inventory["apps"]}
    except (ValueError, KeyError, TypeError, store.CorruptContentError):
        log.exception("unreadable application inventory")
        return None


# --- retention and maintenance -----------------------------------------------------------------------


def effective_retention(device: Device) -> RetentionPolicy:
    return RetentionPolicy(**(device.retention or {}))


def apply_retention(job: Job) -> dict[str, Any]:
    assert job.device_id is not None  # noqa: S101
    with session_scope() as db:
        device = db.get_one(Device, job.device_id)
        repository = db.scalar(select(Repository).where(Repository.device_id == device.id))
        latest = snapshot.latest_published(db, device.id)
        if repository is None or latest is None:
            return {"removed": 0}
        expired = set(store.open_repository(repository).snapshots_to_forget(effective_retention(device)))
        backups = [
            backup
            for backup in db.scalars(
                select(Backup).where(Backup.device_id == device.id, Backup.status == BackupStatus.PUBLISHED)
            )
            if backup.snapshot_id in expired and not backup.protected and backup.id != latest.id
        ]
        snapshot.forget_backups(db, device.id, backups)
        return {"removed": len(backups)}


def delete_backup(job: Job) -> dict[str, Any]:
    with session_scope() as db:
        backup = db.get_one(Backup, uuid.UUID(job.payload["backup_id"]))
        if backup.status != BackupStatus.PUBLISHED:
            return {"skipped": backup.status}
        if backup.protected:
            raise PermanentError("backup is protected")
        snapshot.forget_backups(db, backup.device_id, [backup])
        return {"removed": 1}


def prune_repository(job: Job) -> dict[str, Any] | None:
    with session_scope() as db:
        repository = db.scalar(select(Repository).where(Repository.device_id == job.device_id))
        if repository is None or not repository.initialized:
            return None
        restic = store.open_repository(repository)
        before = restic.stats().physical_bytes
        restic.prune()
        stats = restic.stats()
        repository.physical_bytes = stats.physical_bytes
        repository.uncompressed_bytes = stats.uncompressed_bytes
        repository.last_prune_at = utcnow()
        return {"physical_bytes_before": before, "physical_bytes_after": stats.physical_bytes}


def check_repository(job: Job) -> dict[str, Any] | None:
    subset = job.payload.get("read_data_subset")
    with session_scope() as db:
        repository = db.scalar(select(Repository).where(Repository.device_id == job.device_id))
        if repository is None or not repository.initialized:
            return None
        device = db.get_one(Device, repository.device_id)
        repository.last_check_at = utcnow()
        try:
            store.open_repository(repository).check(subset)
        except ResticError as exc:
            repository.integrity, repository.integrity_detail = Integrity.CORRUPT, exc.stderr[-2000:]
            _report_corruption(db, device, "Il controllo del repository ha trovato errori.")
            return {"integrity": Integrity.CORRUPT, "detail": exc.stderr[-2000:]}
        full = subset == "100%"
        repository.integrity = Integrity.VERIFIED if full else Integrity.SAMPLED
        repository.integrity_detail = None
        return {"integrity": repository.integrity}


def verify_backup(job: Job) -> dict[str, Any]:
    """Read a whole backup back and compare every file with the hash computed by the phone."""
    with session_scope() as db:
        backup = db.get_one(Backup, uuid.UUID(job.payload["backup_id"]))
        if backup.status != BackupStatus.PUBLISHED or backup.seq is None or backup.snapshot_id is None:
            raise PermanentError("backup is not published")
        device = db.get_one(Device, backup.device_id)
        repository = db.scalar(select(Repository).where(Repository.device_id == device.id))
        assert repository is not None  # noqa: S101
        expected = {
            row.path: row.sha256
            for row in db.scalars(select(FileVersion).where(snapshot.versions_at(device.id, backup.seq)))
        }
        problems: list[str] = []
        try:
            with store.open_repository(repository).open_archive(backup.snapshot_id) as stream:
                with tarfile.open(fileobj=stream, mode="r|") as archive:
                    for member in archive:
                        path = member.name.removeprefix("./").lstrip("/")
                        content = archive.extractfile(member) if member.isfile() else None
                        if content is None or path in (paths.MANIFEST, paths.FILE_LIST):
                            continue
                        digest = hashlib.sha256()
                        while chunk := content.read(READ_SIZE):
                            digest.update(chunk)
                        if expected.pop(path, None) != digest.hexdigest():
                            problems.append(path)
        except (ResticError, tarfile.TarError, OSError) as exc:
            problems.append(f"lettura interrotta: {exc}")
        problems.extend(f"mancante: {path}" for path in list(expected)[:100])
        backup.verified_at = utcnow()
        backup.integrity = Integrity.CORRUPT if problems else Integrity.VERIFIED
        if problems:
            _report_corruption(db, device, f"Backup n. {backup.seq}: {len(problems)} problemi rilevati.")
        return {"integrity": backup.integrity, "problems": problems[:100]}


def _report_corruption(db: Session, device: Device, body: str) -> None:
    notify(
        db, "integrity_error", f"Errore di integrità nei backup di {device.name}", body=body,
        severity="error", user_id=device.owner_id, device_id=device.id,
    )  # fmt: skip


def deliver_notification(job: Job) -> dict[str, Any] | None:
    with session_scope() as db:
        channel = db.get(NotificationChannel, uuid.UUID(job.payload["channel_id"]))
        notification = db.get(Notification, uuid.UUID(job.payload["notification_id"]))
        if channel is None or notification is None or not channel.enabled:
            return None
        deliver(channel, notification)
        channel.last_error = None
        return {"channel": channel.name}


def delivery_failed(db: Session, job: Job) -> None:
    channel = db.get(NotificationChannel, uuid.UUID(job.payload["channel_id"]))
    if channel:
        channel.last_error = (job.error or "")[:500]


HANDLERS: dict[str, Handler] = {
    "finalize_backup": finalize_backup,
    "apply_retention": apply_retention,
    "delete_backup": delete_backup,
    "prune_repository": prune_repository,
    "check_repository": check_repository,
    "verify_backup": verify_backup,
    "deliver_notification": deliver_notification,
}
FAILURE_HOOKS: dict[str, FailureHook] = {
    "finalize_backup": finalize_failed,
    "deliver_notification": delivery_failed,
}
