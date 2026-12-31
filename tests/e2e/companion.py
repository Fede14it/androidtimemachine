#!/usr/bin/env python3
"""The real companion, on a real Android, with a real server: the acceptance scenarios that need a phone.

Expects a server at --server, a running emulator and the two APKs. See .github/workflows/ci.yml.
"""

import argparse
import hashlib
import json
import random
import re
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parents[2] / "virtualization"))
from recover import Phone, Server  # noqa: E402

PACKAGE = "org.androidtimemachine.companion"
PERMISSIONS = (
    "READ_CONTACTS",
    "READ_CALENDAR",
    "WRITE_CALENDAR",
    "READ_SMS",
    "READ_CALL_LOG",
    "POST_NOTIFICATIONS",
    "ACCESS_MEDIA_LOCATION",
)
CATEGORIES = [
    "dcim", "pictures", "screenshots", "movies", "music", "documents", "download", "recordings", "whatsapp",
    "telegram", "contacts", "calendar", "messages", "call_log", "app_inventory", "apks",
]  # fmt: skip


class Interrupted(Exception):
    pass


def step(text: str) -> None:
    print(f"✓ {text}", flush=True)


def instrument(phone: Phone, test: str, tolerate: str = "", **arguments: str) -> None:
    extras = [part for key, value in {"server": "-", **arguments}.items() for part in ("-e", key, value)]
    output = phone.shell(
        "am", "instrument", "-w", "-e", "class", f"{PACKAGE}.ServerFlowTest#{test}", *extras,
        f"{PACKAGE}.test/androidx.test.runner.AndroidJUnitRunner",
    )  # fmt: skip
    if "OK (1 test)" not in output:
        if tolerate:
            raise Interrupted
        log = phone.adb("logcat", "-d", "-t", "400", check=False)
        raise SystemExit(f"{test} failed:\n{output}\n--- logcat ---\n{log}")


def published(server: Server, backup: str) -> dict[str, Any]:
    for _ in range(120):
        state = server.json(f"/backups/{backup}")
        if state["status"] in ("published", "failed"):
            assert state["status"] == "published", state
            return state
        time.sleep(1)
    raise SystemExit("The server did not finish the backup in time")


def run_backup(server: Server, phone: Phone, device: str) -> dict[str, Any]:
    instrument(phone, "backup")
    return published(server, server.json(f"/backups?device_id={device}")[0]["id"])


def resumed_backup(server: Server, device: str, previous: str) -> dict[str, Any]:
    """Android starts a transfer again by itself when the network is back. Asking too would make two backups."""
    for _ in range(300):
        latest = server.json(f"/backups?device_id={device}&limit=1")[0]
        if latest["id"] != previous and latest["status"] == "published" and not latest["partial"]:
            return latest
        time.sleep(1)
    raise SystemExit("The phone did not resume the backup by itself")


def cut_network_during_upload(server: Server, phone: Phone, device: str, previous: str) -> None:
    for _ in range(300):
        latest = server.json(f"/backups?device_id={device}&limit=1")[0]
        if latest["id"] != previous and latest["uploaded_bytes"] > 5_000_000:
            phone.shell("cmd", "connectivity", "airplane-mode", "enable")
            return
        time.sleep(0.3)


def sha_on_phone(phone: Phone, path: str) -> str:
    return phone.shell("sha256sum", path).split()[0]


def call(phone: Phone, number: str) -> None:
    phone.adb("emu", "gsm", "call", number)
    time.sleep(3)
    phone.adb("emu", "gsm", "cancel", number)


def arrives(phone: Phone, uri: str, text: str, send: Callable[[], object]) -> None:
    """Sends until Android itself has the item: only then a backup without it is a fault of the app."""
    for _ in range(12):
        send()
        for _ in range(10):
            if text in phone.shell("content", "query", "--uri", uri):
                return
            time.sleep(1)
    raise AssertionError(f"{text} never reached {uri}")


def screen(phone: Phone) -> str:
    phone.shell("rm", "-f", "/data/local/tmp/ui.xml")
    phone.shell("uiautomator", "dump", "/data/local/tmp/ui.xml", check=False)
    return phone.shell("cat", "/data/local/tmp/ui.xml", check=False)


def tap(phone: Phone, *labels: str, seconds: int = 60, scroll: bool = False, beside: str = "") -> None:
    """Touches the first of these texts that appears, as a person would, once `beside` is on screen too."""
    seen, start, end = "", "1000", "600"
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        before, seen = seen, screen(phone)
        for label in labels if beside.lower() in seen.lower() else ():
            pattern = (
                rf'text="{re.escape(label)}"[^>]*enabled="true"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"'
            )
            if found := re.search(pattern, seen, re.IGNORECASE):
                left, top, right, bottom = map(int, found.groups())
                phone.shell("input", "tap", str((left + right) // 2), str((top + bottom) // 2))
                return
        # Nothing can be read while the screen moves: scrolling then would pass over what is looked for.
        if scroll and seen:
            if seen == before:
                start, end = end, start  # The end of the page.
            phone.shell("input", "swipe", "300", start, "300", end, "800")
        time.sleep(1)
    raise SystemExit(f"{labels} never appeared:\n{seen}")


def sms_holder(phone: Phone) -> str:
    # The command that answers directly does not exist on Android 12.
    found = re.search(r"name=android\.app\.role\.SMS\s[^}]*?holders=(\S+)", phone.shell("dumpsys", "role"))
    return found[1] if found else ""


def restore_apps_and_messages(server: Server, phone: Phone, device: str, backup: str) -> None:
    """An application and an SMS go away and come back, with the confirmations that Android asks for."""
    package, own_app = f"{PACKAGE}.test", sms_holder(phone)
    server.json(
        "/restores",
        {
            "backup_id": backup, "target_device_id": device,
            "paths": [f"apks/{package}", "data/messages/messages.json"],
        },
    )  # fmt: skip
    # The package of the tests is the application to reinstall, so the restore starts from the app itself.
    phone.adb("uninstall", package)
    # Without this Android accepts the deletion and does nothing.
    phone.shell("appops", "set", "com.android.shell", "WRITE_SMS", "allow")
    phone.shell("content", "delete", "--uri", "content://sms")
    phone.shell("appops", "set", "com.android.shell", "WRITE_SMS", "default")
    assert "Ciao dal test" not in phone.shell("content", "query", "--uri", "content://sms")
    phone.shell("appops", "set", PACKAGE, "REQUEST_INSTALL_PACKAGES", "allow")
    phone.shell("am", "start", "-W", "-n", f"{PACKAGE}/.ui.MainActivity")

    def report() -> dict[str, Any]:
        return server.json("/restores")[0]["report"] or {}

    def until(probe: Callable[[], bool], message: str) -> None:
        for _ in range(60):
            if probe():
                return
            time.sleep(1)
        texts = re.findall(r'text="([^"]+)"', screen(phone))
        log = phone.adb("logcat", "-d", "-t", "3000", check=False)
        ours = [
            line
            for line in log.splitlines()
            if re.search(r"WM-|timemachine|role|AndroidRuntime", line, re.IGNORECASE)
        ]
        raise SystemExit(
            "\n".join([f"{message}: {report()}", f"SMS: {sms_holder(phone)}", str(texts), *ours[-150:]])
        )

    tap(phone, "Ripristina")
    until(lambda: bool(report()), "the restore did not end")
    assert [app["state"] for app in report()["apps"]] == ["waiting"], report()
    assert report()["messages"]["state"] == "waiting", report()
    assert package not in phone.shell("pm", "list", "packages", package)

    tap(phone, "Installa")
    tap(phone, "Install")  # Android's own question.
    until(lambda: report()["apps"][0]["state"] == "installed", "the application was not installed")
    assert package in phone.shell("pm", "list", "packages", package)
    step("app reinstallata dal backup con la conferma di Android")

    tap(phone, "Importa", scroll=True)
    tap(phone, "Android Time Machine", beside="Set as default")
    tap(phone, "Set as default")
    until(lambda: report()["messages"]["state"] != "waiting", "the messages were not imported")
    assert report()["messages"]["state"] == "imported", report()
    assert "Ciao dal test" in phone.shell("content", "query", "--uri", "content://sms")
    until(lambda: sms_holder(phone) == own_app, "the app for messages did not come back")
    step(f"SMS importati, app dei messaggi di nuovo {own_app}: {json.dumps(report()['messages'])}")


def bounds_centre(node: str) -> tuple[str, str]:
    left, top, right, bottom = map(int, re.findall(r"\d+", node.split('bounds="')[1])[:4])
    return str((left + right) // 2), str((top + bottom) // 2)


def prepare_wireless_debugging(phone: Phone) -> None:
    phone.shell("svc", "wifi", "enable")
    phone.shell("cmd", "wifi", "connect-network", "AndroidWifi", "open", check=False)
    # What seven touches on the build number do.
    phone.shell("settings", "put", "global", "development_settings_enabled", "1")


def qr_codes(server: Server, phone: Phone, expected: int) -> list[dict[str, Any]]:
    """The app offers one, and takes it back once paired."""
    for _ in range(60):
        if len(codes := server.json("/devices/wireless-pairings")) == expected:
            return codes
        time.sleep(1)
    raise SystemExit(
        f"QR codes: {len(codes)}, not {expected}: {re.findall(r'text="([^"]+)"', screen(phone))}"
    )


def pair_with_qr_code(server: Server, phone: Phone) -> None:
    """The dashboard shows the code. Nothing can hold it before the camera: Android is told what it would read in it."""
    phone.shell("am", "force-stop", PACKAGE)
    phone.shell("am", "start", "-W", "-n", f"{PACKAGE}/.ui.MainActivity")
    tap(phone, "Associa con codice QR", scroll=True)
    payload = qr_codes(server, phone, 1)[0]["qr_payload"]
    read = re.fullmatch(r"WIFI:T:ADB;S:([^;]+);P:([^;]+);;", payload)
    assert read, payload
    # IAdbManager.enablePairingByQrCode, the ninth method since Android 11.
    phone.shell("service", "call", "adb", "9", "s16", read[1], "s16", read[2])
    qr_codes(server, phone, 0)
    step("debug wireless associato con il codice QR della dashboard")
    # The other way starts again from an app that is not paired.
    phone.shell("am", "force-stop", PACKAGE)
    preferences = "shared_prefs/companion.xml"
    phone.shell("run-as", PACKAGE, "sed", "-i", "/adb_/d", preferences)
    assert "adb_" not in phone.shell("run-as", PACKAGE, "cat", preferences)


def pair_with_code(phone: Phone) -> None:
    """What the person does once: the code is on screen in the settings, and goes into the app's notification."""
    phone.shell("am", "force-stop", PACKAGE)
    phone.shell("am", "start", "-W", "-n", f"{PACKAGE}/.ui.MainActivity")
    tap(phone, "Associa con il codice", scroll=True)
    tap(phone, "Wireless debugging", scroll=True)
    tap(phone, "Use wireless debugging")
    tap(phone, "Allow")
    tap(phone, "Pair device with pairing code")
    code = None
    for _ in range(30):
        if code := re.search(r'text="(\d{6})"', screen(phone)):
            break
        time.sleep(1)
    assert code, "the phone did not show a pairing code"
    phone.shell("cmd", "statusbar", "expand-notifications")
    title = 'text="Codice del debug wireless"'
    for _ in range(30):
        if title in (shade := screen(phone)):
            break
        time.sleep(1)
    else:
        raise SystemExit(f"the notification for the code is missing:\n{shade}")
    # Below other notifications it is folded, and its button appears by unfolding it.
    if 'text="Scrivi il codice"' not in shade:
        unfold = next(
            node for node in shade.split(title)[1].split("<node") if 'content-desc="Expand"' in node
        )
        phone.shell("input", "tap", *bounds_centre(unfold))
    tap(phone, "Scrivi il codice")
    time.sleep(2)
    phone.shell("input", "text", code[1])
    time.sleep(1)
    send = next(node for node in screen(phone).split("<node") if "remote_input_send" in node)
    phone.shell("input", "tap", *bounds_centre(send))
    for _ in range(40):
        if "Fatto: il telefono è associato" in screen(phone):
            break
        time.sleep(1)
    else:
        raise SystemExit(f"not paired: {re.findall(r'text="([^"]+)"', screen(phone))}")
    phone.shell("cmd", "statusbar", "collapse")
    step("debug wireless associato con il codice, dal telefono stesso")


def restore_without_confirmations(server: Server, phone: Phone, device: str, backup: str) -> None:
    """The application comes back while nobody touches Android's installer, and wireless debugging goes off again."""
    package = f"{PACKAGE}.test"
    body = {"backup_id": backup, "target_device_id": device, "paths": [f"apks/{package}"]}
    server.json("/restores", body)
    phone.adb("uninstall", package)
    phone.shell("appops", "set", PACKAGE, "REQUEST_INSTALL_PACKAGES", "deny")
    phone.shell("am", "force-stop", PACKAGE)
    phone.shell("am", "start", "-W", "-n", f"{PACKAGE}/.ui.MainActivity")
    tap(phone, "Ripristina")
    until_app(server, "waiting")
    prepare_wireless_debugging(phone)
    pair_with_qr_code(server, phone)
    pair_with_code(phone)
    phone.shell("am", "start", "-W", "-n", f"{PACKAGE}/.ui.MainActivity")
    tap(phone, "Installa senza conferme (1)", scroll=True)
    until_app(server, "installed")
    assert package in phone.shell("pm", "list", "packages", package)
    step("app reinstallata senza conferme, con il debug wireless")
    tap(phone, "Spegni", scroll=True)
    for _ in range(30):
        if phone.shell("settings", "get", "global", "adb_wifi_enabled").strip() == "0":
            break
        time.sleep(1)
    else:
        raise SystemExit("wireless debugging is still on")
    step("debug wireless spento dall'app")


def until_app(server: Server, expected: str) -> None:
    state = ""
    for _ in range(60):
        report = server.json("/restores")[0]["report"]
        state = report["apps"][0]["state"] if report else ""
        if state == expected:
            return
        time.sleep(1)
    raise SystemExit(f"the application is {state!r} and not {expected!r}")


def restore_from_store(server: Server, phone: Phone, device: str, backup: str, tests: Path) -> None:
    """The emulator has no store: another installer takes its place, and the app has to notice by itself."""
    package = f"{PACKAGE}.test"
    body = {"backup_id": backup, "target_device_id": device, "paths": [f"play/{package}"]}
    server.json("/restores", body)
    phone.adb("uninstall", package)
    phone.shell("am", "force-stop", PACKAGE)
    phone.shell("am", "start", "-W", "-n", f"{PACKAGE}/.ui.MainActivity")

    tap(phone, "Ripristina")
    until_app(server, "waiting")
    phone.adb("install", str(tests))
    until_app(server, "installed")
    step("app installata da un'altra fonte, riconosciuta e segnata nella dashboard")


def restore_chats(server: Server, phone: Phone, device: str) -> None:
    """The copy of the chats comes back whole and with its names, and the one on the phone is set aside."""
    folder = "/sdcard/Android/media/com.whatsapp/WhatsApp"
    database = f"{folder}/Databases/msgstore.db.crypt15"
    names = (
        "Databases/msgstore.db.crypt15",
        "Databases/msgstore-2026-12-27.1.db.crypt15",
        "Backups/wa.db.crypt15",
    )
    phone.shell("mkdir", "-p", f"{folder}/Databases", f"{folder}/Backups")
    for name in names:
        phone.shell("sh", "-c", f"echo '{name}' > '{folder}/{name}'")
    expected = {name: sha_on_phone(phone, f"{folder}/{name}") for name in names}
    backup = run_backup(server, phone, device)["id"]
    [copy] = server.json(f"/backups/{backup}/whatsapp")["copies"]
    assert (copy["package"], copy["file_count"]) == ("com.whatsapp", len(names)), copy

    # Another set of chats took the place of the first one.
    phone.shell("rm", f"{folder}/{names[1]}")
    phone.shell("sh", "-c", f"echo 'altre chat' > {database}")
    server.json("/restores", {"backup_id": backup, "target_device_id": device, "paths": copy["paths"]})
    instrument(phone, "restore")
    assert {name: sha_on_phone(phone, f"{folder}/{name}") for name in names} == expected
    aside = phone.shell("cat", f"{folder}/Databases (precedente)/msgstore.db.crypt15")
    assert aside.strip() == "altre chat", aside
    listing = phone.shell("ls", f"{folder}/Databases").split()
    assert len(listing) == 2, listing
    report = server.json("/restores")[0]["report"]
    assert (report["restored"], report["skipped"], report["failed"]) == (2, 1, []), report
    step("copia delle chat di WhatsApp ripristinata con i suoi nomi, quella presente messa da parte")


def update_app(server: Server, phone: Phone, device: str, package: Path, data: Path) -> None:
    """A release appears on the server: the app leaves the person alone, then replaces itself without a question."""
    content = package.read_bytes()
    release = {
        "version_code": 99_000_000, "version_name": "99.0.0",
        "size": len(content), "sha256": hashlib.sha256(content).hexdigest(),
    }  # fmt: skip
    folder = data / "companion"
    folder.mkdir(exist_ok=True)
    (folder / f"{release['sha256']}.apk").write_bytes(content)
    (folder / "release.json").write_text(json.dumps(release))
    assert server.json("/app") == release

    def installed() -> str:
        found = re.search(r"versionName=(\S+)", phone.shell("dumpsys", "package", PACKAGE))
        return found[1] if found else ""

    before = installed()
    # Without it Android asks even an app that replaces itself.
    phone.shell("appops", "set", PACKAGE, "REQUEST_INSTALL_PACKAGES", "allow")
    assert before != "99.0.0"
    phone.shell("am", "force-stop", PACKAGE)
    phone.shell("am", "start", "-W", "-n", f"{PACKAGE}/.ui.MainActivity")
    for _ in range(60):
        if "Aggiorna ora" in screen(phone):
            break
        time.sleep(1)
    else:
        raise SystemExit(f"the update is not offered: {re.findall(r'text="([^"]+)"', screen(phone))}")
    time.sleep(20)
    assert installed() == before, "the app replaced itself while the person was looking at it"
    phone.shell("input", "keyevent", "HOME")
    for _ in range(80):
        if installed() == "99.0.0":
            break
        time.sleep(3)
    else:
        log = phone.adb("logcat", "-d", "-t", "5000", check=False)
        ours = [
            line
            for line in log.splitlines()
            if re.search(r"WM-|timemachine|PackageInst|UpdateWorker", line) and "/data/" not in line
        ]
        jobs = phone.shell("dumpsys", "jobscheduler", PACKAGE)[-6000:]
        state = phone.shell("run-as", PACKAGE, "grep", "update", "shared_prefs/companion.xml", check=False)
        raise SystemExit("\n".join(["the app did not update itself", state, jobs, *ours[-150:]]))
    phone.shell("am", "start", "-W", "-n", f"{PACKAGE}/.ui.MainActivity")
    for _ in range(60):
        state = server.json(f"/devices/{device}")
        if state["info"].get("app_version") == "99.0.0":
            break
        time.sleep(1)
    assert (state["status"], state["info"]["app_version"]) == ("approved", "99.0.0"), state["info"]
    step(f"app aggiornata da sola dalla {before} alla 99.0.0, ancora associata")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", default="http://127.0.0.1:8080")
    parser.add_argument("--server-from-phone", default="http://10.0.2.2:8080")
    parser.add_argument("--user", default="admin")
    parser.add_argument("--serial", default="emulator-5554")
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--tests", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="where to write the id of the last backup")
    parser.add_argument("--screenshots", type=Path, required=True)
    parser.add_argument("--update", type=Path, help="a newer version of the app, with the same signature")
    parser.add_argument("--data", type=Path, help="the data folder of the server, to put it there")
    options = parser.parse_args()
    server = Server(options.server, options.user)
    phone = Phone(options.serial)

    phone.adb("install", "-r", str(options.app))
    phone.adb("install", "-r", str(options.tests))
    for permission in PERMISSIONS:
        phone.shell(
            "pm", "grant", PACKAGE, f"android.permission.{permission}", check=permission != "WRITE_CALENDAR"
        )
    phone.shell("appops", "set", PACKAGE, "MANAGE_EXTERNAL_STORAGE", "allow")
    phone.shell("cmd", "deviceidle", "whitelist", f"+{PACKAGE}")
    step("app installata")

    photos = {f"DCIM/Camera/foto {i}.jpg": random.Random(i).randbytes(700_000 + i) for i in range(12)}  # noqa: S311
    large = random.Random(99).randbytes(20_000_000)  # noqa: S311
    with tempfile.TemporaryDirectory() as temporary:
        for path, content in {
            **photos,
            "Movies/lungo.mp4": large,
            "Documents/nota è.txt": b"prima versione",
        }.items():
            file = Path(temporary) / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content)
        for folder in Path(temporary).iterdir():
            phone.adb("push", str(folder), "/sdcard/")
    # The simulated modem loses what arrives before Android is registered on the network.
    arrives(
        phone, "content://sms", "Ciao dal test",
        lambda: phone.adb("emu", "sms", "send", "3331234567", "Ciao dal test"),
    )  # fmt: skip
    arrives(phone, "content://call_log/calls", "3337654321", lambda: call(phone, "3337654321"))
    contacts = "content://com.android.contacts"
    phone.shell(
        "content",
        "insert",
        "--uri",
        f"{contacts}/raw_contacts",
        "--bind",
        "account_type:s:",
        "--bind",
        "account_name:s:",
    )
    raw_id = re.findall(
        r"_id=(\d+)",
        phone.shell("content", "query", "--uri", f"{contacts}/raw_contacts", "--projection", "_id"),
    )[-1]
    for mimetype, value in (("name", "Anna Bianchi"), ("phone_v2", "3331234567")):
        phone.shell(
            "content", "insert", "--uri", f"{contacts}/data", "--bind", f"raw_contact_id:i:{raw_id}",
            "--bind", f"mimetype:s:vnd.android.cursor.item/{mimetype}", "--bind", f"data1:s:{value}",
        )  # fmt: skip
    instrument(phone, "addCalendarEvent")
    step("dati creati sul telefono")

    # Scenario 1: registration.
    token = server.json("/devices/enrollments", {})["token"]
    instrument(phone, "pair", server=options.server_from_phone, token=token)
    device = server.json("/devices")[0]
    server.json(f"/devices/{device['id']}/approve", {})
    policy = {
        **server.json(f"/devices/{device['id']}")["policy"],
        "categories": CATEGORIES,
        "min_battery_percent": 0,
    }
    server.patch(f"/devices/{device['id']}", {"policy": policy})
    step("telefono registrato e approvato")

    # Scenario 2: first backup.
    first = run_backup(server, phone, device["id"])
    assert not first["client_errors"], first["client_errors"]
    skipped = [category for category in first["categories"] if not category["included"]]
    assert not skipped, skipped
    names = {contact["name"] for contact in server.json(f"/backups/{first['id']}/contacts")["items"]}
    assert "Anna Bianchi" in names, names
    threads = server.json(f"/backups/{first['id']}/messages/threads")["items"]
    assert any("Ciao dal test" in thread["snippet"] for thread in threads), threads
    calls = server.json(f"/backups/{first['id']}/calls")["items"]
    assert any(call["number"] == "3337654321" for call in calls), calls
    apps = {app["package"]: app for app in server.json(f"/backups/{first['id']}/apps")["items"]}
    assert apps[PACKAGE]["apk_available"], apps[PACKAGE]
    steps = [b for b in server.json(f"/backups?device_id={device['id']}") if b["partial"]]
    assert steps, "the first backup is larger than ATM_CHECKPOINT_BYTES, but was not archived in steps"
    assert all(b["status"] == "published" and b["file_count"] < first["file_count"] for b in steps), steps
    step(
        f"primo backup in {len(steps) + 1} tappe: {first['file_count']} file, contatti, messaggi, chiamate, calendario e app"
    )

    # Scenarios 3, 4 and 5: only changes travel, and old states stay.
    phone.shell("sh", "-c", "echo seconda versione > '/sdcard/Documents/nota è.txt'")
    phone.shell("rm", "/sdcard/DCIM/Camera/foto 0.jpg")
    second = run_backup(server, phone, device["id"])
    assert second["uploaded_bytes"] < 2_000_000, second
    listing = server.json(f"/backups/{second['id']}/files?path=storage/DCIM/Camera")
    assert listing["total_files"] == 11, listing["total_files"]
    step(f"secondo backup: inviati {second['uploaded_bytes']} byte su {second['logical_bytes']}")

    # Scenarios 6 and 7: restore on the phone, without touching what is there.
    for path in ("DCIM/Camera/foto 1.jpg", "Movies/lungo.mp4"):
        phone.shell("rm", f"/sdcard/{path}")
    restore = server.json(
        "/restores",
        {
            "backup_id": first["id"], "target_device_id": device["id"], "conflict_policy": "rename",
            "paths": ["storage/DCIM", "storage/Movies", "storage/Documents", "data/contacts"],
        },
    )  # fmt: skip
    instrument(phone, "restore")
    for name in ("foto 0.jpg", "foto 1.jpg"):
        assert (
            sha_on_phone(phone, f"/sdcard/DCIM/Camera/{name}")
            == hashlib.sha256(photos[f"DCIM/Camera/{name}"]).hexdigest()
        )
    assert sha_on_phone(phone, "/sdcard/Movies/lungo.mp4") == hashlib.sha256(large).hexdigest()
    assert phone.shell("cat", "/sdcard/Documents/nota è.txt").strip() == "seconda versione"
    assert phone.shell("cat", "/sdcard/Documents/nota è (ripristinato).txt").strip() == "prima versione"
    report = next(item for item in server.json("/restores") if item["id"] == restore["id"])
    assert report["report"]["failed"] == [], report
    step(f"ripristino sul telefono: {json.dumps(report['report'])}")

    restore_apps_and_messages(server, phone, device["id"], first["id"])
    restore_from_store(server, phone, device["id"], first["id"], options.tests)
    restore_without_confirmations(server, phone, device["id"], first["id"])

    restore_chats(server, phone, device["id"])

    # Scenario 8: a network that fails during the upload.
    with tempfile.NamedTemporaryFile(suffix=".bin") as file:
        file.write(random.Random(7).randbytes(60_000_000))  # noqa: S311
        file.flush()
        phone.adb("push", file.name, "/sdcard/Download/grande.bin")
        expected = hashlib.sha256(Path(file.name).read_bytes()).hexdigest()
    # Slow enough for the network to disappear halfway.
    server.patch(f"/devices/{device['id']}", {"policy": {**policy, "max_upload_kbps": 32_000}})
    cutter = threading.Thread(
        target=cut_network_during_upload, args=(server, phone, device["id"], second["id"])
    )
    cutter.start()
    try:
        instrument(phone, "backup", tolerate="yes")
        raise SystemExit("The backup was not interrupted: the test proves nothing")
    except Interrupted:
        pass
    finally:
        cutter.join()
        phone.shell("cmd", "connectivity", "airplane-mode", "disable")
    server.patch(f"/devices/{device['id']}", {"policy": policy})
    if int(phone.shell("getprop", "ro.build.version.sdk")) >= 34:
        third = resumed_backup(server, device["id"], second["id"])
    else:
        time.sleep(15)
        third = run_backup(server, phone, device["id"])
    found = server.json(f"/backups/{third['id']}/search?q=grande.bin")
    assert found[0]["sha256"] == expected, found
    assert third["uploaded_bytes"] < 60_000_000, "The upload was not resumed"
    step(f"rete interrotta durante l'invio: ripreso, solo {third['uploaded_bytes']} byte ancora da inviare")

    phone.shell("am", "start", "-W", "-n", f"{PACKAGE}/.ui.MainActivity")
    time.sleep(5)
    phone.shell("screencap", "-p", "/data/local/tmp/app.png")
    options.screenshots.mkdir(exist_ok=True)
    phone.adb("pull", "/data/local/tmp/app.png", str(options.screenshots / "app.png"))
    options.output.write_text(third["id"])
    if options.update:
        update_app(server, phone, device["id"], options.update, options.data)


if __name__ == "__main__":
    main()
