"""Periodic housekeeping. Runs in every worker; an advisory lock lets one of them act."""

import logging
import shutil
import threading
import time
from datetime import timedelta

from sqlalchemy import delete, or_, select, text
from sqlalchemy.orm import Session

from atm import app_release
from atm.config import get_settings
from atm.db import session_scope
from atm.engine import snapshot, store
from atm.models import (
    Backup,
    BackupStatus,
    Device,
    DeviceStatus,
    Enrollment,
    Job,
    JobStatus,
    Notification,
    PendingEntry,
    RefreshSession,
    Repository,
    VirtualPhone,
    utcnow,
)
from atm.notify import notify
from atm.worker.queue import enqueue

log = logging.getLogger(__name__)
_LOCK = 0x41544D02

ABANDONED_UPLOAD = timedelta(days=7)
CHECK_EVERY = timedelta(days=7)
PRUNE_EVERY = timedelta(days=7)
KEEP_JOBS = timedelta(days=90)


def tick() -> None:
    with session_scope() as db:
        if not db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": _LOCK}):
            return
        _schedule_maintenance(db)
        _warn_about_devices(db)
        _warn_about_space(db)
        _clean_up(db)
    store.evict_cache()
    # Outside of the transaction: the download may last minutes.
    if release := app_release.check_if_due():
        with session_scope() as db:
            notify(
                db, "app_release", f"Nuova versione dell'app: {release.version_name}",
                body="I telefoni si aggiornano da soli al prossimo contatto con il server.",
            )  # fmt: skip


def _schedule_maintenance(db: Session) -> None:
    now = utcnow()
    for repository in db.scalars(select(Repository).where(Repository.initialized)):
        if repository.last_check_at is None or repository.last_check_at < now - CHECK_EVERY:
            # A different 5% each time is read back, on top of the full structure check.
            enqueue(db, "check_repository", repository.device_id, unique=True, read_data_subset="5%")
        if repository.last_prune_at is None or repository.last_prune_at < now - PRUNE_EVERY:
            enqueue(db, "prune_repository", repository.device_id, unique=True)


def _notified_since(db: Session, kind: str, since_hours: int, device: Device | None = None) -> bool:
    query = select(Notification.id).where(
        Notification.kind == kind, Notification.created_at > utcnow() - timedelta(hours=since_hours)
    )
    if device:
        query = query.where(Notification.device_id == device.id)
    return db.scalar(query.limit(1)) is not None


def _warn_about_devices(db: Session) -> None:
    settings, now = get_settings(), utcnow()
    for device in db.scalars(select(Device).where(Device.status == DeviceStatus.APPROVED)):
        latest = snapshot.latest_published(db, device.id)
        reference = latest.finished_at if latest and latest.finished_at else device.created_at
        stale = timedelta(hours=settings.stale_backup_hours)
        if now - reference > stale and not _notified_since(db, "backup_missing", 24, device):
            notify(
                db, "backup_missing", f"Nessun backup recente di {device.name}",
                body=f"L'ultimo backup completato risale a più di {settings.stale_backup_hours} ore fa.",
                severity="warning", user_id=device.owner_id, device_id=device.id,
            )  # fmt: skip
        offline = timedelta(minutes=settings.device_offline_minutes)
        seen = device.last_seen_at or device.created_at
        if now - seen > offline and not _notified_since(db, "device_offline", 24, device):
            notify(
                db, "device_offline", f"{device.name} non si collega",
                body="Il telefono non contatta il server da troppo tempo.",
                severity="warning", user_id=device.owner_id, device_id=device.id,
            )  # fmt: skip


def _warn_about_space(db: Session) -> None:
    settings = get_settings()
    free = shutil.disk_usage(settings.data_dir).free
    if free < settings.min_free_bytes and not _notified_since(db, "low_space", 24):
        notify(
            db, "low_space", "Spazio di archiviazione quasi esaurito",
            body=f"Restano {free // 1024**2} MiB: i nuovi upload vengono rifiutati.", severity="error",
        )  # fmt: skip


def _clean_up(db: Session) -> None:
    now = utcnow()
    abandoned = list(
        db.scalars(
            select(Backup).where(
                Backup.status == BackupStatus.UPLOADING, Backup.last_activity_at < now - ABANDONED_UPLOAD
            )
        )
    )
    for backup in abandoned:
        backup.status, backup.finished_at = BackupStatus.ABORTED, now
        backup.error = "nessuna attività per 7 giorni"
    # Blobs of failed backups are kept for a while, so that they need not be uploaded again.
    busy = select(Backup.device_id).where(
        or_(
            Backup.status.in_([BackupStatus.UPLOADING, BackupStatus.QUEUED, BackupStatus.PROCESSING]),
            Backup.last_activity_at > now - ABANDONED_UPLOAD,
        )
    )
    db.flush()
    for device_id in db.scalars(select(Device.id).where(Device.id.not_in(busy))):
        if store.device_staging(device_id).exists():
            store.clear_staging(device_id)

    options = {"synchronize_session": False}
    closed = select(Backup.id).where(Backup.status.in_([BackupStatus.ABORTED, BackupStatus.FAILED]))
    db.execute(delete(PendingEntry).where(PendingEntry.backup_id.in_(closed)), execution_options=options)
    db.execute(
        delete(Job).where(
            Job.finished_at < now - KEEP_JOBS, Job.status.in_([JobStatus.SUCCEEDED, JobStatus.FAILED])
        ),
        execution_options=options,
    )
    db.execute(delete(RefreshSession).where(RefreshSession.expires_at < now), execution_options=options)
    # Expired phones are deleted by the service that runs them, even when this server is off.
    db.execute(delete(VirtualPhone).where(VirtualPhone.expires_at < now), execution_options=options)
    db.execute(
        delete(Enrollment).where(Enrollment.expires_at < now - timedelta(days=30)), execution_options=options
    )


def run_forever(stop: threading.Event) -> None:
    while not stop.is_set():
        started = time.monotonic()
        try:
            tick()
        except Exception:
            log.exception("housekeeping failed")
        stop.wait(max(1.0, 60 - (time.monotonic() - started)))
