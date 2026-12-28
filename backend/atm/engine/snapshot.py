"""Turns what a phone uploaded into a complete, published restic snapshot.

A phone only uploads new content, but every restic snapshot must hold the whole tree so that it can be
browsed and restored with restic alone. Keeping a plain mirror of the phone would double the space and
leave the data unencrypted. Instead, each unchanged file is represented by a sparse placeholder with the
size and mtime recorded in the parent snapshot: restic's documented change detection then references the
parent's content without opening the file.

That is only safe if restic agrees on which files are unchanged, so the counts it reports must match the
expected ones exactly. Otherwise the snapshot is dropped and the backup fails.
"""

import json
import logging
import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import BigInteger, String, delete, func, insert, or_, select, update
from sqlalchemy.orm import Session

from atm.engine import paths, store
from atm.engine.restic import ResticError, ResticRepository, SnapshotSummary
from atm.models import (
    Backup,
    BackupStatus,
    Device,
    FileVersion,
    Integrity,
    PendingEntry,
    Repository,
    any_of,
    utcnow,
)

log = logging.getLogger(__name__)

SAMPLE_FILES = 20
SAMPLE_MAX_BYTES = 64 * 1024**2


class SnapshotError(RuntimeError):
    pass


@dataclass
class ChangeSet:
    unchanged: list[tuple[PendingEntry, FileVersion]] = field(default_factory=list)
    # Paths whose content must be written into the new snapshot.
    written: list[PendingEntry] = field(default_factory=list)
    closed: list[FileVersion] = field(default_factory=list)
    added: int = 0
    modified: int = 0
    deleted: int = 0
    renamed: int = 0


def compute_changes(
    entries: dict[str, PendingEntry], current: dict[str, FileVersion], included: set[str]
) -> ChangeSet:
    changes = ChangeSet()
    added: list[PendingEntry] = []
    for path, entry in entries.items():
        version = current.get(path)
        if version is None:
            added.append(entry)
            changes.written.append(entry)
        elif version.sha256 == entry.sha256 and version.size == entry.size:
            changes.unchanged.append((entry, version))
        else:
            changes.modified += 1
            changes.written.append(entry)
            changes.closed.append(version)

    missing = [version for path, version in current.items() if path not in entries]
    changes.closed.extend(missing)
    # Files of a category left out of this backup are absent from the snapshot but were not deleted.
    removed_by_sha: dict[str, int] = {}
    for version in missing:
        if version.category in included:
            changes.deleted += 1
            removed_by_sha[version.sha256] = removed_by_sha.get(version.sha256, 0) + 1
    for entry in added:
        if removed_by_sha.get(entry.sha256, 0) > 0:
            removed_by_sha[entry.sha256] -= 1
            changes.renamed += 1
            changes.deleted -= 1
        else:
            changes.added += 1
    return changes


def current_versions(db: Session, device_id: uuid.UUID) -> dict[str, FileVersion]:
    rows = db.scalars(
        select(FileVersion).where(FileVersion.device_id == device_id, FileVersion.last_seq.is_(None))
    )
    return {row.path: row for row in rows}


def versions_at(device_id: uuid.UUID, seq: int) -> Any:
    """SQL condition selecting the files that were present in one backup."""
    return (
        (FileVersion.device_id == device_id)
        & (FileVersion.first_seq <= seq)
        & or_(FileVersion.last_seq.is_(None), FileVersion.last_seq >= seq)
    )


def latest_published(db: Session, device_id: uuid.UUID) -> Backup | None:
    return db.scalar(
        select(Backup)
        .where(Backup.device_id == device_id, Backup.status == BackupStatus.PUBLISHED)
        .order_by(Backup.seq.desc())
        .limit(1)
    )


def build_and_publish(db: Session, backup: Backup) -> None:
    """Create the snapshot, verify it and publish it. The caller commits."""
    device = db.get_one(Device, backup.device_id)
    repository = db.scalar(select(Repository).where(Repository.device_id == device.id))
    if repository is None:
        raise SnapshotError("device has no repository")
    restic = store.open_repository(repository)
    if not repository.initialized:
        restic.init()
        repository.initialized = True
    tag = f"atm-{backup.id}"
    # Left by an attempt that crashed between the snapshot and its publication.
    restic.forget([snapshot["id"] for snapshot in restic.snapshots(tag)])

    parent = latest_published(db, device.id)
    entries = {
        entry.path: entry
        for entry in db.scalars(select(PendingEntry).where(PendingEntry.backup_id == backup.id))
    }
    current = current_versions(db, device.id)
    included = {item["category"] for item in backup.categories if item.get("included")}
    changes = compute_changes(entries, current, included)
    highest = db.scalar(select(func.max(Backup.seq)).where(Backup.device_id == device.id)) or 0
    seq = highest + 1

    tree = store.device_staging(device.id) / "trees" / str(backup.id)
    shutil.rmtree(tree, ignore_errors=True)
    tree.mkdir(parents=True)
    try:
        mtimes = _build_tree(db, device, tree, changes, current)
        _write_manifest(tree, backup, device, seq, entries)
        summary = restic.backup(
            tree, parent=parent.snapshot_id if parent else None, host=str(device.id), tag=tag
        )
        try:
            _check_counts(summary, changes)
            _verify_sample(restic, summary.snapshot_id, changes.written, tree.parent)
        except (SnapshotError, store.CorruptContentError, ResticError):
            restic.forget([summary.snapshot_id])
            raise
    finally:
        shutil.rmtree(tree, ignore_errors=True)

    if parent is not None and changes.closed:
        db.execute(
            update(FileVersion)
            .where(any_of(FileVersion.id, [version.id for version in changes.closed], BigInteger))
            .values(last_seq=parent.seq),
            execution_options={"synchronize_session": False},
        )
    if changes.written:
        db.execute(
            insert(FileVersion),
            [_version_row(device.id, entry, seq, mtimes[entry.path]) for entry in changes.written],
        )
    db.execute(delete(PendingEntry).where(PendingEntry.backup_id == backup.id))

    backup.seq = seq
    backup.snapshot_id = summary.snapshot_id
    backup.status = BackupStatus.PUBLISHED
    backup.integrity = Integrity.SAMPLED
    backup.verified_at = backup.finished_at = utcnow()
    backup.error = None
    backup.stored_bytes = summary.stored_bytes
    backup.file_count = len(entries)
    backup.logical_bytes = sum(entry.size for entry in entries.values())
    backup.files_added = changes.added
    backup.files_modified = changes.modified
    backup.files_deleted = changes.deleted
    backup.files_renamed = changes.renamed
    stats = restic.stats()
    repository.physical_bytes = stats.physical_bytes
    repository.uncompressed_bytes = stats.uncompressed_bytes
    db.flush()


def _version_row(device_id: uuid.UUID, entry: PendingEntry, seq: int, mtime_ns: int) -> dict[str, Any]:
    parent, name = paths.split_path(entry.path)
    return {
        "device_id": device_id,
        "path": entry.path,
        "parent": parent,
        "name": name,
        "category": entry.category,
        "sha256": entry.sha256,
        "size": entry.size,
        "mtime_ms": entry.mtime_ms,
        "snapshot_mtime_ns": mtime_ns,
        "first_seq": seq,
    }


def _build_tree(
    db: Session, device: Device, tree: Path, changes: ChangeSet, current: dict[str, FileVersion]
) -> dict[str, int]:
    """Fill the staging tree and return the mtime given to each written file."""
    made: set[Path] = set()

    def prepare(path: str) -> Path:
        target = tree / path
        if target.parent not in made:
            target.parent.mkdir(parents=True, exist_ok=True)
            made.add(target.parent)
        return target

    for entry, version in changes.unchanged:
        target = prepare(entry.path)
        with target.open("wb") as placeholder:
            placeholder.truncate(version.size)
        os.utime(target, ns=(version.snapshot_mtime_ns, version.snapshot_mtime_ns))

    _recover_known_content(db, device.id, changes.written)
    mtimes: dict[str, int] = {}
    linked: set[str] = set()
    for entry in changes.written:
        target = prepare(entry.path)
        blob = store.blob_path(device.id, entry.sha256)
        if entry.sha256 in linked:
            shutil.copyfile(blob, target)  # A second hard link would share its mtime.
        else:
            os.link(blob, target)
            linked.add(entry.sha256)
        mtime_ns = entry.mtime_ms * 1_000_000
        previous = current.get(entry.path)
        if previous and previous.size == entry.size and previous.snapshot_mtime_ns == mtime_ns:
            # The content changed but size and mtime did not: restic would wrongly reuse the old one.
            mtime_ns += 1_000
        os.utime(target, ns=(mtime_ns, mtime_ns))
        mtimes[entry.path] = mtime_ns
    return mtimes


def _recover_known_content(db: Session, device_id: uuid.UUID, written: list[PendingEntry]) -> None:
    """Fetch content that the server already has, for example after a rename, from older snapshots."""
    absent = {
        entry.sha256: entry for entry in written if not store.blob_path(device_id, entry.sha256).exists()
    }
    if not absent:
        return
    known: dict[str, FileVersion] = {}
    for version in db.scalars(
        select(FileVersion)
        .where(FileVersion.device_id == device_id, any_of(FileVersion.sha256, absent, String))
        .order_by(FileVersion.first_seq)
    ):
        known[version.sha256] = version
    lost = [entry.path for sha, entry in absent.items() if sha not in known]
    lost += [
        version.path
        for version in store.extract_many(
            db, [(version, store.blob_path(device_id, sha)) for sha, version in known.items()]
        )
    ]
    if lost:
        raise SnapshotError(f"content missing from the server for {len(lost)} files, such as {lost[0]}")


def _write_manifest(
    tree: Path, backup: Backup, device: Device, seq: int, entries: dict[str, PendingEntry]
) -> None:
    """Make the snapshot self-describing, so the database can be rebuilt from the repository."""
    (tree / ".atm").mkdir()
    # Sorted, one line per file: consecutive lists share most of their chunks.
    with (tree / paths.FILE_LIST).open("w", encoding="utf-8") as output:
        for path in sorted(entries):
            entry = entries[path]
            record = {
                "path": path,
                "sha256": entry.sha256,
                "size": entry.size,
                "mtime_ms": entry.mtime_ms,
                "category": entry.category,
            }
            output.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    manifest = {
        "format": 1,
        "backup_id": str(backup.id),
        "seq": seq,
        "started_at": backup.started_at.isoformat(),
        "trigger": backup.trigger,
        "partial": backup.partial,
        "device": {"id": str(device.id), "name": device.name, "info": device.info},
        "categories": backup.categories,
        "client_errors": backup.client_errors,
        "file_count": len(entries),
        "logical_bytes": sum(entry.size for entry in entries.values()),
        "file_list_sha256": store.hash_file(tree / paths.FILE_LIST),
    }
    (tree / paths.MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8")


def _check_counts(summary: SnapshotSummary, changes: ChangeSet) -> None:
    read = summary.files_new + summary.files_changed
    expected_read = len(changes.written) + 2  # plus the two manifest files
    if summary.files_unmodified != len(changes.unchanged) or read != expected_read:
        raise SnapshotError(
            "restic disagrees on which files changed: "
            f"{summary.files_unmodified} reused instead of {len(changes.unchanged)}, "
            f"{read} read instead of {expected_read}"
        )


def _verify_sample(
    restic: ResticRepository, snapshot_id: str, written: list[PendingEntry], folder: Path
) -> None:
    """Read some of the new files back from the repository and compare them with the phone's hashes."""
    sample = [entry for entry in written if entry.size <= SAMPLE_MAX_BYTES][:SAMPLE_FILES]
    if not sample:
        return
    with tempfile.TemporaryDirectory(dir=folder, prefix="verify-") as temporary:
        restic.restore_files(snapshot_id, [entry.path for entry in sample], Path(temporary))
        for entry in sample:
            restored = Path(temporary) / entry.path
            if not restored.is_file() or store.hash_file(restored) != entry.sha256:
                raise store.CorruptContentError(f"{entry.path}: the stored copy differs from the original")


def forget_backups(db: Session, device_id: uuid.UUID, backups: list[Backup]) -> None:
    """Drop snapshots and every file version that no remaining backup refers to. The caller commits."""
    if not backups:
        return
    repository = db.scalar(select(Repository).where(Repository.device_id == device_id))
    if repository is None:
        raise SnapshotError("device has no repository")
    restic = store.open_repository(repository)
    existing = {snapshot["id"] for snapshot in restic.snapshots()}
    restic.forget([b.snapshot_id for b in backups if b.snapshot_id in existing])  # type: ignore[misc]
    for backup in backups:
        backup.status = BackupStatus.EXPIRED
        backup.snapshot_id = None
    db.flush()

    latest = latest_published(db, device_id)
    if latest is None:
        db.execute(delete(FileVersion).where(FileVersion.device_id == device_id))
        return
    holder = (
        select(Backup.id)
        .where(
            Backup.device_id == FileVersion.device_id,
            Backup.status == BackupStatus.PUBLISHED,
            Backup.seq >= FileVersion.first_seq,
            or_(FileVersion.last_seq.is_(None), Backup.seq <= FileVersion.last_seq),
        )
        .exists()
    )
    options = {"synchronize_session": False}
    db.execute(
        delete(FileVersion).where(FileVersion.device_id == device_id, ~holder), execution_options=options
    )
    # NULL means "present in the latest backup", which may now be an older one.
    db.execute(
        update(FileVersion)
        .where(FileVersion.device_id == device_id, FileVersion.last_seq >= latest.seq)
        .values(last_seq=None),
        execution_options=options,
    )
