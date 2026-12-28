#!/usr/bin/env python3
"""Virtual phones used as a person would, from the dashboard in Chrome, with a real Android and real isolation.

Needs the server, virtualization/orchestrator.py on this machine, and a backup made by tests/e2e/companion.py.
"""

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from playwright.sync_api import Locator, Page, sync_playwright

NUMBER = "3331234567"
CONTACT = "Anna Bianchi"
PACKAGE = "org.androidtimemachine.companion"


class Server:
    def __init__(self, url: str):
        self.url, self.token = url, ""
        self.token = self(
            "POST", "/auth/login", {"username": "admin", "password": os.environ["ATM_PASSWORD"]}
        )["access_token"]

    def __call__(self, method: str, path: str, body: Any = None) -> Any:
        request = urllib.request.Request(f"{self.url}/api/v1{path}", method=method)
        request.add_header("Authorization", f"Bearer {self.token}")
        if body is not None:
            request.data = json.dumps(body).encode()
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=600) as answer:
                content = answer.read()
        except urllib.error.HTTPError as error:
            raise AssertionError(f"{method} {path}: {error.code} {error.read().decode()}") from error
        return json.loads(content) if content else None

    def phone(self, phone_id: str) -> dict[str, Any]:
        return next(phone for phone in self("GET", "/virtual")["phones"] if phone["id"] == phone_id)

    def wait(self, phone_id: str, status: str, minutes: int = 12) -> dict[str, Any]:
        for _ in range(minutes * 20):
            phone = self.phone(phone_id)
            if phone["status"] == status:
                return phone
            assert phone["status"] != "failed", phone["error"]
            time.sleep(3)
        raise AssertionError(f"still {phone['status']}, expected {status}")


def adb(*command: str, check: bool = True) -> str:
    """Only possible on this machine, by entering the phone's network namespace."""
    pid = subprocess.check_output(["pgrep", "-xf", "sleep infinity"], text=True).split()[0]
    inside = ["nsenter", f"--target={pid}", "--user", "--net", "--preserve-credentials"]
    done = subprocess.run([*inside, "adb", "-s", "emulator-5554", *command], capture_output=True, text=True)
    assert done.returncode == 0 or not check, done.stderr + done.stdout
    return done.stdout.strip()


def shell(command: str) -> str:
    return adb("shell", command)


def reaches_internet() -> bool:
    return "yes" in shell("toybox nc -w 10 github.com 443 </dev/null >/dev/null 2>&1 && echo yes || echo no")


def until(probe: Any, message: str, seconds: int = 30) -> None:
    for _ in range(seconds):
        if probe():
            return
        time.sleep(1)
    raise AssertionError(message)


def foreground() -> str:
    return shell("dumpsys activity activities | grep -m1 topResumedActivity || true")


def on_screen() -> str:
    shell("rm -f /data/local/tmp/ui.xml; uiautomator dump /data/local/tmp/ui.xml")
    return shell("cat /data/local/tmp/ui.xml || true")  # No file while the screen is still moving.


def contact_open() -> bool:
    """The app stays in the same activity, so only what is on the screen tells the open contact from the list."""
    screen = on_screen()
    # A hint of the app that names this section can cover the contact, and then it is all that Android describes.
    return "Contact settings" in screen or any(
        NUMBER in re.sub(r"\D", "", value) for value in re.findall(r'="([^"]+)"', screen)
    )


def bounds_of(attribute: str) -> list[int]:
    found = re.search(rf'{attribute}[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', on_screen())
    assert found, f"{attribute} is not on the screen"
    return [int(value) for value in found.groups()]


def tap(canvas: Locator, bounds: list[int]) -> None:
    left, top, right, bottom = bounds
    width, height = map(int, shell("wm size").split()[-1].split("x"))
    box = canvas.bounding_box()
    assert box
    canvas.click(
        position={
            "x": (left + right) / 2 / width * box["width"],
            "y": (top + bottom) / 2 / height * box["height"],
        }
    )


def use_the_screen(page: Page, phone_id: str, screenshots: Path) -> None:
    page.goto("/virtual")
    page.get_by_role("button", name="Mostra lo schermo").click()
    canvas = page.locator("canvas[data-state=live]")
    canvas.wait_for(timeout=60_000)
    shell("am start -W -a android.intent.action.VIEW -d content://com.android.contacts/contacts")
    time.sleep(5)
    contact = bounds_of(f'text="{CONTACT}"')
    page.screenshot(path=str(screenshots / "dashboard.png"), full_page=True)
    colours = canvas.evaluate(
        "c => new Set(new Uint32Array(c.getContext('2d').getImageData(0, 0, c.width, c.height).data.buffer)).size"
    )
    assert colours > 50, "the canvas is empty"

    assert not contact_open(), "the contact is already open"
    tap(canvas, contact)
    until(contact_open, "a click on the canvas did not open the contact")
    page.screenshot(path=str(screenshots / "contact.png"), full_page=True)
    page.get_by_role("button", name="Home", exact=True).click()
    until(lambda: "auncher" in foreground(), "the Home button did not work")
    print("✓ schermo nel browser: video, tocco e tasti", flush=True)

    shell(f"am start -W -n {PACKAGE}/.ui.MainActivity")
    time.sleep(5)
    tap(canvas, bounds_of('class="android.widget.EditText"'))
    # At the pace of a person: letters sent all in the same instant did not all reach the companion's field.
    page.keyboard.type("scritto dal browser", delay=100)
    until(lambda: "scritto dal browser" in on_screen(), "the text typed in the browser did not arrive")
    # More than once: a rotation asked while Android still draws the previous one can be lost.
    for name, wide in (("landscape", True), ("portrait", False)) * 3:
        page.get_by_role("button", name="Ruota lo schermo").click()
        until(lambda wide=wide: canvas.evaluate("c => c.width > c.height") == wide, f"no {name} video")
        page.screenshot(path=str(screenshots / f"{name}.png"), full_page=True)
    print("✓ testo dalla tastiera e rotazione", flush=True)


def exchange_files(page: Page) -> None:
    name, content = "prova è #1.txt", b"dal browser"
    page.get_by_role("button", name="Scambia file").click()
    page.locator("input[type=file]").set_input_files(
        {"name": name, "mimeType": "text/plain", "buffer": content}
    )
    save = page.get_by_role("button", name=f"Scarica {name}")
    save.wait_for()
    assert shell(f"cat '/sdcard/Download/{name}'") == content.decode()
    with page.expect_download() as download:
        save.click()
    assert Path(download.value.path()).read_bytes() == content
    print("✓ file inviato al telefono e riscaricato", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", default="http://127.0.0.1:8080")
    parser.add_argument("--public-url", required=True, help="ATM_PUBLIC_URL, mapped to this machine")
    parser.add_argument("--backup", required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--screenshots", type=Path, required=True)
    options = parser.parse_args()
    options.screenshots.mkdir(exist_ok=True)
    server = Server(options.server)
    assert server("GET", "/virtual")["available"]

    body = {"backup_id": options.backup, "name": "Recupero storico", "network": False, "expires_hours": 24}
    phone_id = server("POST", "/virtual", body)["id"]
    report = server.wait(phone_id, "running")["report"]
    options.report.write_text(json.dumps(report, indent=2, ensure_ascii=False))
    subprocess.run(
        [sys.executable, str(Path(__file__).with_name("check_recovery.py")), options.report], check=True
    )
    print("✓ telefono virtuale creato e riempito dal server", flush=True)

    assert not reaches_internet(), "a phone without network reached the Internet"
    for port in (5037, 5554, 5555):
        with socket.socket() as probe:
            assert probe.connect_ex(("127.0.0.1", port)) != 0, (
                f"port {port} is open outside the phone's network"
            )
    print("✓ nessuna rete, e porte di adb chiuse all'esterno", flush=True)

    host = options.public_url.split("//")[1].split(":")[0]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", args=[
            f"--host-resolver-rules=MAP {host} 127.0.0.1",
            f"--unsafely-treat-insecure-origin-as-secure={options.public_url}",
        ])  # fmt: skip
        page = browser.new_page(base_url=options.public_url, viewport={"width": 1280, "height": 1000})
        page.goto("/")
        page.locator("input[autocomplete=username]").fill("admin")
        page.locator("input[type=password]").fill(os.environ["ATM_PASSWORD"])
        page.locator("button[type=submit]").click()
        page.get_by_role("link", name="Ambienti virtuali").wait_for()
        try:
            use_the_screen(page, phone_id, options.screenshots)
            exchange_files(page)
        except Exception:
            page.screenshot(path=str(options.screenshots / "failure.png"), full_page=True)
            print("On the phone:", re.findall(r'(?:text|content-desc)="([^"]+)"', on_screen()), flush=True)
            raise
        browser.close()

    server("POST", f"/virtual/{phone_id}/snapshots/prima/save")
    shell("echo dopo > /sdcard/Download/dopo.txt; sync")
    server("POST", f"/virtual/{phone_id}/snapshots/prima/load")
    assert "dopo.txt" not in shell("ls /sdcard/Download"), "the snapshot did not bring the phone back"
    server("POST", f"/virtual/{phone_id}/snapshots/prima/delete")
    print("✓ snapshot salvato, ripreso ed eliminato", flush=True)

    shell("echo resta > /sdcard/Download/resta.txt; sync")
    server("POST", f"/virtual/{phone_id}/stop")
    server.wait(phone_id, "stopped", 3)
    server("POST", f"/virtual/{phone_id}/start")
    server.wait(phone_id, "running", 8)
    server("POST", f"/virtual/{phone_id}/restart")
    server.wait(phone_id, "running", 8)
    assert shell("cat /sdcard/Download/resta.txt") == "resta"
    names = shell("content query --uri content://com.android.contacts/contacts --projection display_name")
    assert CONTACT in names
    server("DELETE", f"/virtual/{phone_id}")
    print("✓ spento, riacceso e riavviato con gli stessi dati, eliminato", flush=True)

    backups = server("GET", "/backups?published_only=true")
    newest, previous = [backup for backup in backups if not backup["partial"]][:2]
    body |= {
        "backup_id": previous["id"], "name": "Telefono di emergenza", "network": True, "expires_hours": None,
        "folders": ["Documents", "Download"],
    }  # fmt: skip
    phone_id = server("POST", "/virtual", body)["id"]
    assert server.wait(phone_id, "running")["report"]["files"]["recovered"] > 0
    assert not shell("ls /sdcard/DCIM/Camera 2>/dev/null || true"), "a folder left out was copied"
    until(reaches_internet, "the phone with network does not reach the Internet", 60)
    print("✓ telefono di emergenza con Internet", flush=True)

    assert "grande.bin" not in shell("ls /sdcard/Download")
    shell("echo mio > /sdcard/Download/mio.txt")
    server("POST", f"/virtual/{phone_id}/refresh")
    phone = server.wait(phone_id, "running")
    assert phone["backup_id"] == newest["id"] and not phone["error"], phone
    files = phone["report"]["files"]
    assert files["recovered"] == files["expected"], files
    assert {"grande.bin", "mio.txt"} <= set(shell("ls /sdcard/Download").split())
    names = shell("content query --uri content://com.android.contacts/contacts --projection display_name")
    assert names.count(CONTACT) == 1, names
    server("DELETE", f"/virtual/{phone_id}")
    print("✓ file del telefono di emergenza aggiornati all'ultimo backup", flush=True)


if __name__ == "__main__":
    main()
