"""Thin wrapper around the restic binary."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from atm.config import RetentionPolicy

READ_SIZE = 1024 * 1024
_GLOB = re.compile(r"[\\*?\[\]]")


class ResticError(RuntimeError):
    def __init__(self, command: str, code: int, stderr: str) -> None:
        self.code = code
        self.stderr = stderr
        super().__init__(f"restic {command} failed with exit code {code}: {stderr.strip()[-2000:]}")


@dataclass(frozen=True)
class SnapshotSummary:
    snapshot_id: str
    files_new: int
    files_changed: int
    files_unmodified: int
    stored_bytes: int


@dataclass(frozen=True)
class RepositoryStats:
    physical_bytes: int
    uncompressed_bytes: int


class ResticRepository:
    def __init__(self, path: Path, password: str, binary: str = "restic") -> None:
        self.path = path
        self._password = password
        self._binary = binary

    def _command(self, *args: str) -> list[str]:
        # Repositories are on local or NFS storage, so restic's own cache would only duplicate data.
        return [self._binary, "--no-cache", "--retry-lock", "2m", *args]

    def _environment(self) -> dict[str, str]:
        # The password goes through the environment: command lines are visible to every local user.
        keep = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "TMPDIR", "TZ")}
        return keep | {
            "RESTIC_REPOSITORY": str(self.path),
            "RESTIC_PASSWORD": self._password,
            # The output is kept in memory: at the default 60 lines a second hours of backup would fill it.
            "RESTIC_PROGRESS_FPS": "0.1",
        }

    def _run(self, *args: str, cwd: Path | None = None) -> str:
        result = subprocess.run(
            self._command(*args), env=self._environment(), cwd=cwd, capture_output=True, text=True
        )
        if result.returncode != 0:
            raise ResticError(args[0], result.returncode, result.stderr)
        return result.stdout

    def init(self) -> None:
        if (self.path / "config").exists():
            return
        self.path.mkdir(parents=True, exist_ok=True)
        self._run("init")

    def backup(self, tree: Path, *, parent: str | None, host: str, tag: str) -> SnapshotSummary:
        """Snapshot `tree`. Files matching the parent's size and mtime are not read, only referenced."""
        change_detection = ["--parent", parent, "--ignore-inode"] if parent else ["--force"]
        output = self._run(
            "backup", "--json", "--host", host, "--tag", tag, *change_detection, ".", cwd=tree
        )  # fmt: skip
        for line in reversed(output.splitlines()):
            message = json.loads(line)
            if message.get("message_type") == "summary":
                return SnapshotSummary(
                    snapshot_id=message["snapshot_id"],
                    files_new=message["files_new"],
                    files_changed=message["files_changed"],
                    files_unmodified=message["files_unmodified"],
                    stored_bytes=message.get("data_added_packed", message["data_added"]),
                )
        raise ResticError("backup", 0, "no summary in output")

    def snapshots(self, tag: str | None = None) -> list[dict[str, Any]]:
        args = ["snapshots", "--json"] + (["--tag", tag] if tag else [])
        return json.loads(self._run(*args)) or []

    def restore_files(self, snapshot_id: str, paths: list[str], target: Path) -> None:
        """Restore exactly these files below `target`, opening the repository only once."""
        includes = [arg for path in paths for arg in ("--include", "/" + _GLOB.sub(r"\\\g<0>", path))]
        self._run("restore", snapshot_id, "--target", str(target), *includes)

    @contextmanager
    def open_file(self, snapshot_id: str, path: str) -> Iterator[IO[bytes]]:
        with self._dump("dump", snapshot_id, f"/{path}") as stream:
            yield stream

    @contextmanager
    def open_archive(self, snapshot_id: str, path: str = "", archive: str = "tar") -> Iterator[IO[bytes]]:
        with self._dump("dump", "--archive", archive, snapshot_id, f"/{path}") as stream:
            yield stream

    @contextmanager
    def _dump(self, *args: str) -> Iterator[IO[bytes]]:
        # A file and not a pipe for stderr: a full pipe that nobody reads would block restic.
        with tempfile.TemporaryFile() as errors:
            # Quiet, or the notice that it is waiting for a lock would end up inside the file.
            process = subprocess.Popen(
                self._command("--quiet", *args),
                env=self._environment(),
                stdout=subprocess.PIPE,
                stderr=errors,
            )
            assert process.stdout is not None  # noqa: S101
            try:
                yield process.stdout
                # Reached only when the caller did not raise: drain so the exit code is meaningful.
                while process.stdout.read(READ_SIZE):
                    pass
                code = process.wait()
            finally:
                process.stdout.close()
                if process.poll() is None:
                    process.kill()
                    process.wait()
            if code != 0:
                errors.seek(0)
                raise ResticError(args[0], code, errors.read().decode(errors="replace"))

    def snapshots_to_forget(self, policy: RetentionPolicy) -> list[str]:
        """Ask restic which snapshots a policy would drop, without dropping them."""
        rules = {
            "--keep-hourly": policy.hourly,
            "--keep-daily": policy.daily,
            "--keep-weekly": policy.weekly,
            "--keep-monthly": policy.monthly,
            "--keep-yearly": policy.yearly,
        }
        args = [text for flag, value in rules.items() if value for text in (flag, str(value))]
        if not args:
            return []  # An all-zero policy means "keep everything", not "delete everything".
        if policy.keep_all_hours:
            args += ["--keep-within", f"{policy.keep_all_hours}h"]
        output = self._run("forget", "--dry-run", "--json", "--group-by", "", *args)
        groups = json.loads(output) if output.strip() else []
        return [snapshot["id"] for group in groups for snapshot in group.get("remove") or []]

    def forget(self, snapshot_ids: list[str]) -> None:
        if snapshot_ids:
            self._run("unlock")  # Only removes locks left by dead processes.
            self._run("forget", *snapshot_ids)

    def prune(self) -> None:
        self._run("unlock")
        self._run("prune")

    def check(self, read_data_subset: str | None = None) -> None:
        self._run("unlock")
        self._run("check", *(["--read-data-subset", read_data_subset] if read_data_subset else []))

    def stats(self) -> RepositoryStats:
        data = json.loads(self._run("stats", "--mode", "raw-data", "--json"))
        size = data["total_size"]
        return RepositoryStats(size, data.get("total_uncompressed_size", size))


def restic_available(binary: str) -> bool:
    return shutil.which(binary) is not None
