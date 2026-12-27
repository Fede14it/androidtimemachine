"""Durable job queue on PostgreSQL."""

import logging
import threading
import traceback
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import or_, select, text, update
from sqlalchemy.orm import Session, aliased

from atm import events
from atm.db import session_scope
from atm.models import Device, Job, JobStatus, utcnow

log = logging.getLogger(__name__)

HEARTBEAT_SECONDS = 15
STALE_AFTER = timedelta(minutes=2)
_CLAIM_LOCK = 0x41544D01

Handler = Callable[[Job], dict[str, Any] | None]
FailureHook = Callable[[Session, Job], None]


class PermanentError(RuntimeError):
    """Retrying cannot help."""


def enqueue(
    db: Session,
    kind: str,
    device_id: uuid.UUID | None = None,
    *,
    max_attempts: int = 1,
    unique: bool = False,
    **payload: Any,
) -> Job | None:
    """Add a job. With `unique`, do nothing if the same one is already waiting or running."""
    if unique:
        same_device = Job.device_id == device_id if device_id else Job.device_id.is_(None)
        pending = select(Job.id).where(
            Job.kind == kind, same_device, Job.payload == payload,
            Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
        )  # fmt: skip
        if db.scalar(pending.limit(1)):
            return None
    job = Job(kind=kind, device_id=device_id, payload=payload, max_attempts=max_attempts)
    db.add(job)
    db.flush()
    return job


def claim() -> Job | None:
    """Take the oldest runnable job. Jobs of one device never overlap: they share a repository."""
    other = aliased(Job)
    busy = select(other.id).where(other.device_id == Job.device_id, other.status == JobStatus.RUNNING)
    with session_scope() as db:
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _CLAIM_LOCK})
        job = db.scalar(
            select(Job)
            .where(
                Job.status == JobStatus.QUEUED,
                Job.run_after <= utcnow(),
                or_(Job.device_id.is_(None), ~busy.exists()),
            )
            .order_by(Job.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if job is None:
            return None
        job.status = JobStatus.RUNNING
        job.attempts += 1
        job.started_at = job.heartbeat_at = utcnow()
        return job


def _beat(job_id: uuid.UUID, stop: threading.Event) -> None:
    while not stop.wait(HEARTBEAT_SECONDS):
        try:
            with session_scope() as db:
                db.execute(update(Job).where(Job.id == job_id).values(heartbeat_at=utcnow()))
        except Exception:
            log.exception("heartbeat of job %s failed", job_id)


def execute(job: Job, handlers: dict[str, Handler], on_failure: dict[str, FailureHook]) -> None:
    stop = threading.Event()
    beat = threading.Thread(target=_beat, args=(job.id, stop), daemon=True)
    beat.start()
    _announce(job, JobStatus.RUNNING)
    try:
        result = handlers[job.kind](job)
    except Exception as exc:
        log.error("job %s (%s) failed\n%s", job.id, job.kind, traceback.format_exc())
        status = _finish_failed(job.id, str(exc), on_failure, permanent=isinstance(exc, PermanentError))
    else:
        with session_scope() as db:
            row = db.get_one(Job, job.id)
            row.status, row.result, row.error = JobStatus.SUCCEEDED, result, None
            row.finished_at = utcnow()
        status = JobStatus.SUCCEEDED
    finally:
        stop.set()
        beat.join()
    _announce(job, status)


def _finish_failed(
    job_id: uuid.UUID, error: str, on_failure: dict[str, FailureHook], permanent: bool = False
) -> JobStatus:
    with session_scope() as db:
        row = db.get_one(Job, job_id)
        row.error = error[:4000]
        if row.attempts < row.max_attempts and not permanent:
            row.status = JobStatus.QUEUED
            row.run_after = utcnow() + timedelta(seconds=20 * 2**row.attempts)
            return JobStatus.QUEUED
        row.status = JobStatus.FAILED
        row.finished_at = utcnow()
        if row.kind in on_failure:
            on_failure[row.kind](db, row)
        return JobStatus.FAILED


def recover_stale(on_failure: dict[str, FailureHook]) -> None:
    """Requeue or fail jobs whose worker died."""
    with session_scope() as db:
        stale = list(
            db.scalars(
                select(Job.id).where(
                    Job.status == JobStatus.RUNNING, Job.heartbeat_at < utcnow() - STALE_AFTER
                )
            )
        )
    for job_id in stale:
        log.warning("job %s lost its worker", job_id)
        _finish_failed(job_id, "worker stopped while running this job", on_failure)


def _announce(job: Job, status: str) -> None:
    with session_scope() as db:
        device = db.get(Device, job.device_id) if job.device_id else None
        events.publish(
            "job", user_id=device.owner_id if device else None, id=job.id, job_kind=job.kind, status=status,
            device_id=job.device_id,
        )  # fmt: skip
