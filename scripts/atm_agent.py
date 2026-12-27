#!/usr/bin/env python3
"""Reference client of the companion protocol, for a folder on a computer.

It lets you load an existing copy of a phone (for example a Smart Switch export) without the Android
app, and it is the client used by the end-to-end tests.

    atm_agent.py enroll --server https://atm.example.lan --token TOKEN --name "Vecchio telefono"
    atm_agent.py backup --root /percorso/copia
    atm_agent.py restore --id UUID --root /percorso/destinazione

Files below --root use the snapshot layout: storage/..., data/..., apks/..., external/...
"""

import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

FOLDER_CATEGORIES = {
    "DCIM": "dcim", "Pictures": "pictures", "Movies": "movies", "Music": "music",
    "Documents": "documents", "Download": "download", "Recordings": "recordings",
}  # fmt: skip
DATA_CATEGORIES = {
    "contacts": "contacts", "calendar": "calendar", "messages": "messages", "calls": "call_log",
    "apps": "app_inventory",
}  # fmt: skip


def category_of(path: str) -> str:
    root, _, rest = path.partition("/")
    first = rest.partition("/")[0]
    if root == "storage":
        return FOLDER_CATEGORIES.get(first, "custom")
    return {"apks": "apks", "external": "custom"}.get(root) or DATA_CATEGORIES.get(first, "custom")


def sha256_of(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Agent:
    def __init__(self, http: httpx.Client, state: dict[str, Any], save: Callable[[dict[str, Any]], None]):
        self.http, self.state, self._save = http, state, save
        self._access = ""

    def _store_tokens(self, answer: dict[str, Any]) -> None:
        self._access = answer["access_token"]
        self.state.update(device_id=answer["device_id"], refresh_token=answer["refresh_token"])
        self._save(self.state)

    def enroll(self, token: str, name: str, info: dict[str, Any] | None = None) -> None:
        self.state.setdefault("installation_id", str(uuid.uuid4()))
        body = {"token": token, "installation_id": self.state["installation_id"], "name": name}
        answer = self.http.post("/api/device/v1/enroll", json={**body, "info": info or {}})
        answer.raise_for_status()
        self._store_tokens(answer.json())

    def call(self, method: str, path: str, **options: Any) -> httpx.Response:
        for attempt in range(2):
            if not self._access:
                tokens = self.http.post(
                    "/api/device/v1/token", json={"refresh_token": self.state["refresh_token"]}
                )
                tokens.raise_for_status()
                self._store_tokens(tokens.json())
            headers = {**options.pop("headers", {}), "Authorization": f"Bearer {self._access}"}
            answer = self.http.request(method, f"/api/device/v1{path}", headers=headers, **options)
            if answer.status_code != 401 or attempt:
                return answer
            self._access = ""
        raise AssertionError("unreachable")

    def ok(self, method: str, path: str, **options: Any) -> Any:
        answer = self.call(method, path, **options)
        if answer.is_error:
            raise RuntimeError(f"{method} {path}: HTTP {answer.status_code} {answer.text}")
        return answer.json() if answer.content else None

    def scan(self, root: Path) -> list[dict[str, Any]]:
        entries = []
        for file in sorted(root.rglob("*")):
            if file.is_symlink() or not file.is_file():
                continue
            path, stat = file.relative_to(root).as_posix(), file.stat()
            entries.append(
                {
                    "path": path,
                    "category": category_of(path),
                    "sha256": sha256_of(file),
                    "size": stat.st_size,
                    "mtime_ms": stat.st_mtime_ns // 1_000_000,
                }  # fmt: skip
            )
        return entries

    def upload(self, backup_id: str, file: Path, sha256: str, offset: int, chunk_size: int) -> int:
        sent = 0
        with file.open("rb") as stream:
            while True:
                stream.seek(offset)
                chunk = stream.read(chunk_size)
                answer = self.ok(
                    "PUT", f"/backups/{backup_id}/content/{sha256}", params={"offset": offset}, content=chunk,
                    headers={"X-Chunk-SHA256": hashlib.sha256(chunk).hexdigest()},
                )  # fmt: skip
                sent += len(chunk)
                offset = answer["offset"]
                if answer["complete"]:
                    return sent

    def backup(
        self, root: Path, *, chunk_size: int | None = None, categories: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        """Back up `root` and return the backup id with the number of bytes sent."""
        entries = self.scan(root)
        if categories is None:
            categories = [
                {"category": name, "included": True} for name in sorted({e["category"] for e in entries})
            ]
        included = {c["category"] for c in categories if c["included"]}
        entries = [entry for entry in entries if entry["category"] in included]
        sent = 0
        while True:
            backup_id, count, complete = self._send(root, entries, categories, chunk_size)
            sent += count
            commit = {"file_count": len(entries), "errors": [], "partial": not complete}
            self.ok("POST", f"/backups/{backup_id}/commit", json=commit)
            if complete:
                return {"backup_id": backup_id, "sent_bytes": sent}
            self.wait(backup_id)

    def _send(
        self,
        root: Path,
        entries: list[dict[str, Any]],
        categories: list[dict[str, Any]],
        chunk_size: int | None,
    ) -> tuple[str, int, bool]:
        """Send what the server does not have, up to the amount it is ready to receive in one step."""
        started = self.ok("POST", "/backups", json={"trigger": "manual", "categories": categories})
        backup_id, limit = started["backup_id"], started["max_chunk_bytes"]
        local = {entry["sha256"]: entry for entry in entries}
        sent = waiting = 0
        for start in range(0, len(entries), 1000):
            batch = entries[start : start + 1000]
            plan = self.ok("POST", f"/backups/{backup_id}/entries", json={"entries": batch})
            waiting += plan["waiting_bytes"]
            for item in plan["uploads"]:
                if waiting >= started["checkpoint_bytes"]:
                    return backup_id, sent, False
                entry = local[item["sha256"]]
                sent += self.upload(
                    backup_id, root / entry["path"], item["sha256"], item["offset"],
                    min(chunk_size or limit, limit),
                )  # fmt: skip
                waiting += entry["size"]
        return backup_id, sent, True

    def wait(self, backup_id: str) -> None:
        """Until a step is archived, and the server has room for the next one."""
        while (state := self.ok("GET", f"/backups/{backup_id}"))["status"] != "published":
            if state["status"] == "failed":
                raise RuntimeError(state["error"])
            time.sleep(2)

    def restore(self, restore_id: str, root: Path) -> dict[str, Any]:
        plan = self.ok("GET", f"/restores/{restore_id}")
        report: dict[str, Any] = {"restored": 0, "skipped": 0, "failed": []}
        for file in plan["files"]:
            target = root / file["path"]
            if not target.resolve().is_relative_to(root.resolve()):
                raise RuntimeError(f"unsafe path from the server: {file['path']}")
            if target.exists():
                if sha256_of(target) == file["sha256"] or plan["conflict_policy"] == "skip":
                    report["skipped"] += 1
                    continue
                if plan["conflict_policy"] == "rename":
                    target = target.with_name(f"{target.stem} (ripristinato){target.suffix}")
            target.parent.mkdir(parents=True, exist_ok=True)
            answer = self.call("GET", f"/restores/{restore_id}/files/{file['id']}")
            if answer.is_error or hashlib.sha256(answer.content).hexdigest() != file["sha256"]:
                report["failed"].append({"path": file["path"], "error": f"HTTP {answer.status_code}"})
                continue
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as output:
                output.write(answer.content)
            os.utime(output.name, (file["mtime_ms"] / 1000, file["mtime_ms"] / 1000))
            os.replace(output.name, target)
            report["restored"] += 1
        self.ok("POST", f"/restores/{restore_id}/report", json=report)
        return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--state", type=Path, default=Path.home() / ".config/atm-agent.json")
    commands = parser.add_subparsers(dest="command", required=True)
    enroll = commands.add_parser("enroll")
    enroll.add_argument("--server", required=True)
    enroll.add_argument("--token", required=True)
    enroll.add_argument("--name", required=True)
    backup = commands.add_parser("backup")
    backup.add_argument("--root", type=Path, required=True)
    restore = commands.add_parser("restore")
    restore.add_argument("--id", required=True)
    restore.add_argument("--root", type=Path, required=True)
    options = parser.parse_args()

    def save(state: dict[str, Any]) -> None:
        options.state.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(options.state, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w") as output:
            json.dump(state, output)

    state = json.loads(options.state.read_text()) if options.state.exists() else {}
    if options.command == "enroll":
        state["server"] = options.server.rstrip("/")
    if "server" not in state:
        sys.exit("Registra prima questo computer con il comando enroll")
    agent = Agent(httpx.Client(base_url=state["server"], timeout=300), state, save)
    if options.command == "enroll":
        agent.enroll(options.token, options.name)
        print("Registrato: ora approva il dispositivo dalla dashboard.")
    elif options.command == "backup":
        print(json.dumps(agent.backup(options.root)))
    else:
        print(json.dumps(agent.restore(options.id, options.root), ensure_ascii=False))


if __name__ == "__main__":
    main()
