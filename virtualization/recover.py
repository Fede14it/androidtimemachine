#!/usr/bin/env python3
"""Rebuild the recoverable part of a backup inside a running virtual Android, and say what is missing.

This is not the phone: it is a clean Android that receives the files, contacts, calls, messages and
applications found in the backup. Applications start without their private data, which no backup made
without root can contain.

    ATM_PASSWORD=... virtualization/recover.py --server https://atm.example.lan --user mario \\
        --report report.json

It uses adb on this machine, and only touches the emulator given with --serial. Python standard library only.
"""

import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

FILES = "storage"
# The orchestrator reaches each phone through its own network namespace.
ADB = shlex.split(os.environ.get("ATM_ADB", "adb"))
CALL_TYPES = {"incoming": 1, "outgoing": 2, "missed": 3, "rejected": 5, "blocked": 6}
MESSAGE_TYPES = {"inbox": 1, "sent": 2, "draft": 3, "outbox": 4}


class Server:
    def __init__(self, url: str, username: str | None):
        self.url = url.rstrip("/")
        # The orchestrator receives a token that can only read one backup; a person signs in.
        self.token = os.environ.get("ATM_TOKEN", "")
        if not self.token:
            password = os.environ["ATM_PASSWORD"]
            self.token = self.json("/auth/login", {"username": username, "password": password})[
                "access_token"
            ]

    def open(self, path: str, body: Any = None, method: str | None = None) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(f"{self.url}/api/v1{path}", data=data, method=method)  # noqa: S310
        request.add_header("Content-Type", "application/json")
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        return urllib.request.urlopen(request, timeout=600)  # noqa: S310

    def json(self, path: str, body: Any = None) -> Any:
        with self.open(path, body) as answer:
            return json.load(answer)

    def patch(self, path: str, body: Any) -> None:
        self.open(path, body, "PATCH").close()

    def extract(self, backup: str, paths: list[str], folder: Path) -> None:
        """The server verifies the hash of every file before sending it."""
        url = self.json(f"/backups/{backup}/zip-ticket", {"paths": paths})["url"].removeprefix("/api/v1")
        archive = folder / "archive.zip"
        with self.open(url) as answer, archive.open("wb") as output:
            while chunk := answer.read(1024 * 1024):
                output.write(chunk)
        with zipfile.ZipFile(archive) as content:
            content.extractall(folder)
        archive.unlink()


class Phone:
    def __init__(self, serial: str):
        self.serial = serial
        if not serial.startswith("emulator-"):
            raise SystemExit("Per sicurezza funziona solo con un emulatore, non con un telefono collegato.")

    def adb(self, *arguments: str, check: bool = True) -> str:
        done = subprocess.run([*ADB, "-s", self.serial, *arguments], capture_output=True, text=True)
        if check and done.returncode:
            raise RuntimeError(f"adb {arguments[0]}: {(done.stderr or done.stdout).strip()}")
        return done.stdout

    def shell(self, *command: str, check: bool = True) -> str:
        return self.adb("shell", shlex.join(command), check=check)

    def script(self, lines: list[str]) -> None:
        """One adb call for thousands of commands."""
        with tempfile.NamedTemporaryFile("w", suffix=".sh") as file:
            file.write("\n".join(lines) + "\n")
            file.flush()
            self.adb("push", file.name, "/data/local/tmp/recover.sh")
        self.shell("sh", "/data/local/tmp/recover.sh")
        self.shell("rm", "/data/local/tmp/recover.sh")

    def count(self, uri: str) -> int:
        return self.shell("content", "query", "--uri", uri, "--projection", "_id").count("Row: ")


def insert(uri: str, **values: Any) -> str:
    """A shell command that adds a row to a content provider."""
    command = f"content insert --uri {uri}"
    for name, value in values.items():
        kind = "s" if isinstance(value, str) else "l"
        command += " --bind " + shlex.quote(f"{name}:{kind}:{value}")
    return command


def recover_files(
    server: Server, phone: Phone, backup: str, folder: Path, chosen: list[str] | None
) -> dict[str, Any]:
    if chosen == []:
        return {"expected": 0, "recovered": 0, "missing": []}
    try:
        server.extract(backup, [FILES] if chosen is None else [f"{FILES}/{name}" for name in chosen], folder)
    except urllib.error.HTTPError as error:
        if error.code != 422:
            raise
        return {"expected": 0, "recovered": 0, "missing": []}  # The backup has none of these files.
    root = folder / FILES
    files = [file for file in root.rglob("*") if file.is_file()]
    for top in sorted(root.iterdir()):
        # Android/media belongs to the applications and cannot be written in advance.
        phone.adb("push", "-a", str(top), "/sdcard/", check=top.name != "Android")
    # Compared by content. /sdcard is a link, which find would not follow if it were named.
    listed = phone.adb("shell", "cd /sdcard && find . -type f -exec sha256sum {} +", check=False)
    present = {line[66:].removeprefix("./"): line[:64] for line in listed.splitlines()}
    missing = []
    for file in files:
        path = str(file.relative_to(root))
        with file.open("rb") as content:
            if present.get(path) != hashlib.file_digest(content, "sha256").hexdigest():
                missing.append(path)
    phone.shell(
        "content",
        "call",
        "--uri",
        "content://media",
        "--method",
        "scan_volume",
        "--arg",
        "external_primary",
        check=False,
    )
    shutil.rmtree(root)
    return {"expected": len(files), "recovered": len(files) - len(missing), "missing": missing[:100]}


def recover_contacts(server: Server, phone: Phone, backup: str) -> dict[str, Any]:
    contacts = server.json(f"/backups/{backup}/contacts")["items"]
    base = "content://com.android.contacts"
    before = phone.count(f"{base}/raw_contacts")
    lines = []
    for contact in contacts:
        lines.append(insert(f"{base}/raw_contacts", account_type="", account_name=""))
        # The new row's id is only known on the phone.
        newest = f"content query --uri {base}/raw_contacts --projection _id --sort '_id DESC' | head -1"
        lines.append(f"id=$({newest} | sed 's/.*_id=//')")
        rows = [{"mimetype": "vnd.android.cursor.item/name", "data1": contact["name"]}]
        rows += [
            {"mimetype": "vnd.android.cursor.item/phone_v2", "data1": p["value"], "data2": 2}
            for p in contact["phones"]
        ]
        rows += [
            {"mimetype": "vnd.android.cursor.item/email_v2", "data1": e["value"], "data2": 1}
            for e in contact["emails"]
        ]
        lines += [insert(f"{base}/data", **row) + ' --bind raw_contact_id:l:"$id"' for row in rows]
    phone.script(lines or [":"])
    return {"expected": len(contacts), "recovered": phone.count(f"{base}/raw_contacts") - before}


def recover_calls(server: Server, phone: Phone, backup: str) -> dict[str, Any]:
    calls = server.json(f"/backups/{backup}/calls")["items"]
    uri = "content://call_log/calls"
    before = phone.count(uri)
    lines = []
    for call in calls:
        kind = CALL_TYPES.get(call["type"], 1)
        row = {
            "number": call["number"] or "",
            "date": call["date_ms"],
            "duration": call["duration_s"],
            "type": kind,
        }
        lines.append(insert(uri, **row, new=0))
    phone.script(lines or [":"])
    return {"expected": len(calls), "recovered": phone.count(uri) - before}


def recover_messages(server: Server, phone: Phone, backup: str) -> dict[str, Any]:
    threads = server.json(f"/backups/{backup}/messages/threads")["items"]
    messages: list[dict[str, Any]] = []
    for thread in threads:
        for offset in range(0, thread["count"], 1000):
            page = f"/backups/{backup}/messages/threads/{thread['id']}?limit=1000&offset={offset}"
            messages += server.json(page)["items"]
    # Pictures and files of MMS stay in the backup: only texts are written here.
    messages = [message for message in messages if message.get("kind", "sms") == "sms"]
    # Only the default SMS app may write messages. An emulator image without Google Play can act as root.
    phone.adb("root", check=False)
    phone.adb("wait-for-device")
    before = phone.count("content://sms")
    lines = []
    for message in messages:
        kind = MESSAGE_TYPES.get(message["type"], 1)
        row = {"address": message["address"] or "", "date": message["date_ms"], "body": message["body"] or ""}
        lines.append(insert("content://sms", **row, type=kind, read=1))
    phone.script(lines or [":"])
    return {"expected": len(messages), "recovered": phone.count("content://sms") - before}


def recover_apps(server: Server, phone: Phone, backup: str, folder: Path) -> dict[str, Any]:
    apps = [app for app in server.json(f"/backups/{backup}/apps")["items"] if not app.get("system")]
    supported = phone.shell("getprop", "ro.product.cpu.abilist").strip().split(",")
    results = []
    for app in apps:
        name, abis = app["package"], app.get("native_abis") or []
        result = {"package": name, "label": app.get("label")}
        if not app["apk_available"]:
            result["outcome"] = "apk_not_in_backup"
        elif abis and not set(abis) & set(supported):
            result["outcome"] = "incompatible_architecture"
        else:
            target = folder / name
            target.mkdir()
            server.extract(backup, [f"apks/{name}"], target)
            apks = sorted(str(file) for file in target.rglob("*.apk"))
            phone.adb("install-multiple", *apks, check=False)
            installed = f"package:{name}" in phone.shell("pm", "list", "packages", name).split()
            # Split APKs chosen for the phone's screen and processor may not fit the virtual one.
            result["outcome"] = "installed_without_data" if installed else "installation_refused"
        results.append(result)
    installed_count = sum(result["outcome"] == "installed_without_data" for result in results)
    return {"expected": len(apps), "recovered": installed_count, "apps": results}


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--server", required=True)
    parser.add_argument("--user", help="not needed with ATM_TOKEN")
    parser.add_argument("--backup", default="latest", help="id of a backup, or the most recent one")
    parser.add_argument("--serial", default="emulator-5554")
    parser.add_argument("--only", choices=("files",), help="copy this part and leave the rest as it is")
    parser.add_argument("--folders", type=json.loads, help="JSON list of the only storage folders to copy")
    parser.add_argument("--report", type=Path, required=True)
    options = parser.parse_args()
    server = Server(options.server, options.user)
    phone = Phone(options.serial)
    if options.backup == "latest":
        options.backup = server.json("/backups?published_only=true&limit=1")[0]["id"]
    report: dict[str, Any] = {"backup": options.backup, "not_recoverable": [
        "dati privati delle applicazioni", "account e accessi", "password", "impostazioni di sistema",
        "chiavi di Android Keystore", "contenuti protetti da Samsung Knox o da DRM",
    ]}  # fmt: skip
    with tempfile.TemporaryDirectory(prefix="atm-recover-") as temporary:
        folder = Path(temporary)
        for part, run in {
            "files": lambda: recover_files(server, phone, options.backup, folder, options.folders),
            "contacts": lambda: recover_contacts(server, phone, options.backup),
            "calls": lambda: recover_calls(server, phone, options.backup),
            "messages": lambda: recover_messages(server, phone, options.backup),
            "apps": lambda: recover_apps(server, phone, options.backup, folder),
        }.items():
            if options.only not in (None, part):
                continue
            print(f"step: {part}", file=sys.stderr, flush=True)
            try:
                report[part] = run()
            except Exception as error:  # One part must not hide the outcome of the others.
                report[part] = {"error": f"{type(error).__name__}: {error}"}
    options.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if any(isinstance(value, dict) and "error" in value for value in report.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
