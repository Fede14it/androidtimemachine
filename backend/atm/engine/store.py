"""Repositories, staging area and verified extraction."""

import fcntl
import hashlib
import logging
import os
import shutil
import tempfile
import time
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

from sqlalchemy import select
from sqlalchemy.orm import Session

from atm.config import get_settings
from atm.engine.restic import READ_SIZE, ResticError, ResticRepository
from atm.models import Backup, BackupStatus, Device, FileVersion, Repository
from atm.security import decrypt_secret, encrypt_secret, new_token

log = logging.getLogger(__name__)


class CorruptContentError(RuntimeError):
    """What the repository returned is not what the phone sent."""


class ContentUnavailableError(RuntimeError):
    """No published backup holds this content any more."""


def create_repository(db: Session, device: Device) -> Repository:
    repository = Repository(
        device_id=device.id, path=str(device.id), password_encrypted=encrypt_secret(new_token())
    )
    db.add(repository)
    return repository


def open_repository(repository: Repository) -> ResticRepository:
    settings = get_settings()
    # The database stores a path relative to the data directory, so that the data can be moved.
    return ResticRepository(
        settings.repositories_dir / repository.path,
        decrypt_secret(repository.password_encrypted),
        settings.restic_binary,
    )


# --- staging -----------------------------------------------------------------------------------------


def device_staging(device_id: uuid.UUID) -> Path:
    return get_settings().staging / str(device_id)


def blob_path(device_id: uuid.UUID, sha256: str) -> Path:
    return device_staging(device_id) / "blobs" / sha256


def partial_path(device_id: uuid.UUID, sha256: str) -> Path:
    return device_staging(device_id) / "blobs" / f"{sha256}.part"


def checkpoint_bytes() -> int:
    """How much new content a phone may send before it is archived, given the space there is now."""
    settings = get_settings()
    settings.staging.mkdir(parents=True, exist_ok=True)
    # Archived content exists twice until the staging area is emptied, possibly on the same disk.
    room = min(shutil.disk_usage(path).free for path in (settings.data_dir, settings.staging))
    return max(1, min(settings.checkpoint_bytes, (room - settings.min_free_bytes) // 2))


def discard_blobs(device_id: uuid.UUID, shas: Iterable[str]) -> None:
    for sha in shas:
        blob_path(device_id, sha).unlink(missing_ok=True)


def clear_staging(device_id: uuid.UUID) -> None:
    shutil.rmtree(device_staging(device_id), ignore_errors=True)


def hash_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


# --- extraction --------------------------------------------------------------------------------------


def find_backup_holding(db: Session, version: FileVersion) -> Backup:
    query = (
        select(Backup)
        .where(
            Backup.device_id == version.device_id,
            Backup.status == BackupStatus.PUBLISHED,
            Backup.seq >= version.first_seq,
        )
        .order_by(Backup.seq.desc())
        .limit(1)
    )
    if version.last_seq is not None:
        query = query.where(Backup.seq <= version.last_seq)
    backup = db.scalar(query)
    if backup is None:
        raise ContentUnavailableError(version.path)
    return backup


def copy_verified(source: IO[bytes], destination: IO[bytes], sha256: str, size: int, label: str) -> None:
    digest = hashlib.sha256()
    written = 0
    while chunk := source.read(READ_SIZE):
        digest.update(chunk)
        destination.write(chunk)
        written += len(chunk)
    if written != size or digest.hexdigest() != sha256:
        raise CorruptContentError(f"{label}: content does not match the SHA-256 recorded by the phone")


def extract(db: Session, version: FileVersion, destination: Path) -> None:
    """Write one file version to `destination`, which appears only once it is complete and verified."""
    backup = find_backup_holding(db, version)
    repository = db.scalar(select(Repository).where(Repository.device_id == version.device_id))
    assert repository is not None and backup.snapshot_id is not None  # noqa: S101
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=destination.parent, prefix=".extract-")
    try:
        with os.fdopen(descriptor, "wb") as output:
            try:
                with open_repository(repository).open_file(backup.snapshot_id, version.path) as stream:
                    copy_verified(stream, output, version.sha256, version.size, version.path)
            except ResticError as exc:
                raise CorruptContentError(f"{version.path}: {exc}") from exc
        os.replace(temporary, destination)
    finally:
        Path(temporary).unlink(missing_ok=True)


BATCH_FILES = 200
BATCH_BYTES = 1024**3


def extract_many(db: Session, wanted: list[tuple[FileVersion, Path]]) -> list[FileVersion]:
    """Extract several files with few restic runs. Returns those that could not be verified.

    Opening a repository derives its key on purpose slowly, about half a second each time: extracting
    a renamed folder or a page of photos one file at a time would take minutes.
    """
    failed: list[FileVersion] = []
    by_backup: dict[uuid.UUID, tuple[Backup, list[tuple[FileVersion, Path]]]] = {}
    for version, destination in wanted:
        try:
            backup = find_backup_holding(db, version)
        except ContentUnavailableError:
            failed.append(version)
            continue
        by_backup.setdefault(backup.id, (backup, []))[1].append((version, destination))

    for backup, items in by_backup.values():
        repository = db.scalar(select(Repository).where(Repository.device_id == backup.device_id))
        assert repository is not None and backup.snapshot_id is not None  # noqa: S101
        restic = open_repository(repository)
        while items:
            batch, size = [items.pop()], 0
            size = batch[0][0].size
            while items and len(batch) < BATCH_FILES and size + items[-1][0].size <= BATCH_BYTES:
                size += items[-1][0].size
                batch.append(items.pop())
            folder = batch[0][1].parent
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=folder, prefix=".extract-") as temporary:
                try:
                    restic.restore_files(backup.snapshot_id, [v.path for v, _ in batch], Path(temporary))
                except ResticError as exc:
                    log.error("%s", exc)  # Some files may still be good: each one is checked below.
                for version, destination in batch:
                    restored = Path(temporary) / version.path
                    if restored.is_file() and hash_file(restored) == version.sha256:
                        os.replace(restored, destination)
                    else:
                        failed.append(version)
    return failed


@contextmanager
def _exclusive(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def materialize(db: Session, version: FileVersion) -> Path:
    """Return a verified plain copy of a file from the short-lived cache.

    The cache is keyed by device as well as by content, so one user's request can never reveal that
    another user has the same file.
    """
    cache = get_settings().cache / "files"
    target = cache / str(version.device_id) / version.sha256
    if not target.exists():
        # A fixed set of lock files: two requests for one file extract it once.
        with _exclusive(cache / "locks" / version.sha256[:2]):
            if not target.exists():
                evict_cache(reserve=version.size)
                try:
                    extract(db, version, target)
                except CorruptContentError as exc:
                    log.error("%s", exc)  # The user only sees that the copy is damaged.
                    raise
    os.utime(target)
    return target


def is_cached(version: FileVersion) -> bool:
    return (get_settings().cache / "files" / str(version.device_id) / version.sha256).exists()


def prefetch(db: Session, versions: list[FileVersion]) -> None:
    """Fill the cache with files that are about to be requested one by one."""
    if not versions:
        return
    # Together they must fit in the cache: a folder of long videos may be many times larger.
    room = get_settings().cache_max_bytes // 2
    fitting = []
    for version in versions:
        room -= version.size
        if room < 0:
            break
        fitting.append(version)
    folder = get_settings().cache / "files" / str(versions[0].device_id)
    with _exclusive(get_settings().cache / "files" / "locks" / f"batch-{versions[0].device_id}"):
        missing = {v.sha256: v for v in fitting if not (folder / v.sha256).exists()}
        if missing:
            evict_cache(reserve=sum(version.size for version in missing.values()))
            extract_many(db, [(version, folder / sha) for sha, version in missing.items()])


def evict_cache(reserve: int = 0) -> int:
    """Drop expired files, then the least recently used until the cache fits. Returns freed bytes."""
    settings = get_settings()
    root = settings.cache / "files"
    entries = []
    for path in root.glob("*/*"):
        if path.parent.name == "locks" or path.name.startswith(".extract-"):
            continue
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue
        entries.append((stat.st_mtime, stat.st_size, path))
    entries.sort(key=lambda entry: entry[0])
    total = sum(size for _, size, _ in entries)
    deadline = time.time() - settings.cache_ttl_seconds
    freed = 0
    for mtime, size, path in entries:
        if mtime >= deadline and total + reserve <= settings.cache_max_bytes:
            break
        path.unlink(missing_ok=True)
        total -= size
        freed += size
    return freed
