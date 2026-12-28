#!/usr/bin/env python3
"""Creates, shows and removes virtual Android phones on request of the backup server.

Runs on its own machine with KVM, as a normal user, and only answers to who knows ATM_VIRTUAL_TOKEN.
Every phone lives in its own network namespace: its adb and console ports cannot be reached from outside,
and a phone without network has nothing but a loopback interface. Settings are in docs/VIRTUAL_RECOVERY.md.
"""

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shlex
import shutil
import struct
import sys
import tempfile
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

from aiohttp import ClientSession, StreamReader, WSMsgType, web

log = logging.getLogger("orchestrator")
HERE = Path(__file__).parent

SCRCPY_VERSION = "5.2"
SCRCPY_SHA256 = "24c077cb675b72adfa759e9d46a561585201a999fba172e196de85c71aae7e56"
SCRCPY_URL = f"https://github.com/Genymobile/scrcpy/releases/download/v{SCRCPY_VERSION}/scrcpy-server-v{SCRCPY_VERSION}"

SDK = Path(os.environ.get("ANDROID_HOME", Path.home() / "Android/Sdk"))
DATA = Path(os.environ.get("ATM_VIRTUAL_DATA", Path.home() / "atm-virtual"))
SERVER = os.environ.get("ATM_SERVER", "")
TOKEN = os.environ.get("ATM_VIRTUAL_TOKEN", "")
API_LEVEL = os.environ.get("ATM_VIRTUAL_API", "35")
IMAGE = f"system-images;android-{API_LEVEL};google_apis;x86_64"
MAX_RUNNING = int(os.environ.get("ATM_VIRTUAL_MAX_RUNNING", "1"))
MEMORY_MB = int(os.environ.get("ATM_VIRTUAL_MEMORY_MB", "3072"))
CORES = int(os.environ.get("ATM_VIRTUAL_CORES", "2"))
# Minutes without anybody looking before a phone is powered off. Zero never does it.
IDLE_MINUTES = int(os.environ.get("ATM_VIRTUAL_IDLE_MINUTES", "120"))
BASE_DISK_MB = 6144
BOOT_SECONDS = 420
ROTATION_TRIES = 15
MAX_SNAPSHOTS = 5
MAX_FILE_BYTES = 512 * 1024**2
SHARED = "/sdcard/Download"
SNAPSHOT_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
ACTIVE = ("creating", "starting", "recovering", "running", "stopping")

ENVIRONMENT = {
    **{name: value for name, value in os.environ.items() if name != "ATM_VIRTUAL_TOKEN"},
    "ANDROID_HOME": str(SDK),
    "PATH": f"{SDK}/cmdline-tools/latest/bin:{SDK}/platform-tools:{SDK}/emulator:{os.environ['PATH']}",
}


class Problem(Exception):
    """Something to tell the user, in the language of the dashboard."""


async def run(
    *command: str, env: dict[str, str] | None = None, timeout: float = 120, stdin: bytes = b""
) -> str:
    process = await asyncio.create_subprocess_exec(
        *command, env=env or ENVIRONMENT, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )  # fmt: skip
    try:
        output, _ = await asyncio.wait_for(process.communicate(stdin), timeout)
    except BaseException:
        if process.returncode is None:
            process.kill()
        raise
    text = output.decode(errors="replace").strip()
    if process.returncode:
        raise RuntimeError(f"{Path(command[0]).name}: {text[-1000:]}")
    return text


async def end(process: asyncio.subprocess.Process | None, patience: float = 10) -> None:
    if process is None or process.returncode is not None:
        return
    process.terminate()
    try:
        await asyncio.wait_for(process.wait(), patience)
    except TimeoutError:
        process.kill()
        await process.wait()


def name_servers() -> str:
    """The real ones: the local stub of systemd-resolved does not exist in another network namespace."""
    for path in ("/run/systemd/resolve/resolv.conf", "/etc/resolv.conf"):
        if Path(path).exists():
            found = re.findall(r"^nameserver\s+([\d.]+)\s*$", Path(path).read_text(), re.M)
            usable = [address for address in found if not address.startswith("127.")]
            if usable:
                return ",".join(usable[:4])
    return "9.9.9.9"


class Phone:
    def __init__(self, folder: Path, state: dict[str, Any]):
        self.folder = folder
        self.state = state
        self.namespace: asyncio.subprocess.Process | None = None
        self.emulator: asyncio.subprocess.Process | None = None
        self.uplink: asyncio.subprocess.Process | None = None
        self.task: asyncio.Task[None] | None = None
        self.viewers = 0
        self.turns = 0
        self.turning: asyncio.Task[None] | None = None
        self.last_used = time.monotonic()
        self.env = {**ENVIRONMENT, "ANDROID_AVD_HOME": str(folder / "avd")}

    def update(self, **changes: Any) -> None:
        self.state.update(changes)
        temporary = self.folder / "phone.json.new"
        temporary.write_text(json.dumps(self.state, ensure_ascii=False))
        temporary.replace(self.folder / "phone.json")

    @property
    def active(self) -> bool:
        return self.state["status"] in ACTIVE

    # --- processes -----------------------------------------------------------------------------------

    def inside(self, *command: str) -> list[str]:
        """The same command, run in the network of this phone."""
        if self.namespace is None or self.namespace.returncode is not None:
            raise Problem("Il telefono virtuale è spento.")
        return [
            "nsenter",
            f"--target={self.namespace.pid}",
            "--user",
            "--net",
            "--preserve-credentials",
            *command,
        ]

    async def adb(self, *arguments: str, timeout: float = 120) -> str:
        return await run(
            *self.inside("adb", "-s", "emulator-5554", *arguments), env=self.env, timeout=timeout
        )

    async def console(self, *arguments: str, timeout: float = 300) -> None:
        answer = await self.adb("emu", *arguments, timeout=timeout)
        if not answer.endswith("OK"):
            raise RuntimeError(f"emulator: {answer[-500:]}")

    async def create(self) -> None:
        (self.folder / "avd").mkdir(exist_ok=True)
        await run(
            "avdmanager",
            "create",
            "avd",
            "-n",
            "phone",
            "-k",
            IMAGE,
            "-d",
            "pixel_6",
            env=self.env,
            stdin=b"no\n",
        )
        config = self.folder / "avd/phone.avd/config.ini"
        lines = [
            line for line in config.read_text().splitlines() if not line.startswith("disk.dataPartition.size")
        ]
        lines += [f"disk.dataPartition.size={self.state['disk_mb']}M", "hw.keyboard=yes"]
        config.write_text("\n".join(lines) + "\n")

    async def boot(self) -> None:
        self.namespace = await asyncio.create_subprocess_exec(
            "unshare", "--map-root-user", "--net", "sh", "-c", "ip link set lo up && echo ready && exec sleep infinity",
            stdout=asyncio.subprocess.PIPE,
        )  # fmt: skip
        assert self.namespace.stdout
        if await self.namespace.stdout.readline() != b"ready\n":
            raise Problem(
                "Questa macchina non permette di isolare la rete del telefono: vedi VIRTUAL_RECOVERY."
            )
        options = []
        if self.state["network"]:
            self.uplink = await asyncio.create_subprocess_exec(
                "pasta", "--foreground", "--quiet", "--config-net", "--no-map-gw", "-t", "none", "-u", "none",
                "-T", "none", "-U", "none", str(self.namespace.pid),
            )  # fmt: skip
            options = ["-dns-server", name_servers()]
        with (self.folder / "emulator.log").open("wb") as output:
            self.emulator = await asyncio.create_subprocess_exec(
                *self.inside(
                    "emulator", "-avd", "phone", "-no-window", "-no-audio", "-no-boot-anim", "-no-snapshot",
                    "-gpu", "swiftshader_indirect", "-memory", str(MEMORY_MB), "-cores", str(CORES), "-no-metrics",
                    *options,
                ),
                env=self.env, stdin=asyncio.subprocess.DEVNULL, stdout=output, stderr=asyncio.subprocess.STDOUT,
            )  # fmt: skip
        await self.wait_for(
            lambda: self.adb("shell", "getprop sys.boot_completed; ls -d /sdcard/DCIM", timeout=15),
            "1\n/sdcard/DCIM", BOOT_SECONDS,
        )  # fmt: skip
        await self.adb("push", str(DATA / "scrcpy-server"), "/data/local/tmp/scrcpy-server.jar")
        # Nobody turns this phone in their hands: the sensor would only undo a requested rotation.
        await self.adb(
            "shell",
            "wm dismiss-keyguard; svc power stayon true; settings put system accelerometer_rotation 0",
        )
        self.last_used = time.monotonic()

    async def wait_for(self, probe: Callable[[], Awaitable[str]], expected: str, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while True:
            if self.emulator is None or self.emulator.returncode is not None:
                raise Problem("L'emulatore si è fermato: i dettagli sono in emulator.log.")
            try:
                if (await probe()).replace("\r", "") == expected:
                    return
            except (RuntimeError, TimeoutError):
                pass
            if time.monotonic() > deadline:
                raise Problem("Android non si è avviato in tempo.")
            await asyncio.sleep(2)

    # --- rotation ------------------------------------------------------------------------------------

    def rotate(self) -> None:
        """One more turn. While a rotation is under way it only changes which side the phone has to end on."""
        if self.turning and not self.turning.done():
            self.turns += 1
            return
        self.turns = 1
        self.turning = asyncio.create_task(self._turn())

    async def _turn(self) -> None:
        """Android can lose a rotation asked while it still draws the previous one: ask until it is done."""
        try:
            start = await self.landscape()
            for attempt in range(ROTATION_TRIES):
                turns = self.turns
                wanted = start ^ (turns % 2 == 1)
                await self.adb("shell", f"cmd window user-rotation lock {int(wanted)}", timeout=30)
                await asyncio.sleep(1)
                if await self.landscape() == wanted and turns == self.turns:
                    log.info("rotation of %s: landscape %s, attempt %d", self.state["id"], wanted, attempt + 1)
                    return
            # Not an error: an app such as the launcher can refuse to turn.
            log.info("the screen of %s did not turn", self.state["id"])
        except (Problem, RuntimeError, TimeoutError) as error:
            log.warning("rotation of %s: %s", self.state["id"], error)

    async def landscape(self) -> bool:
        display = await self.adb("shell", "dumpsys window displays", timeout=30)
        found = re.search(r"\bcur=(\d+)x(\d+)", display)
        if not found:
            raise RuntimeError("Android does not tell the size of the screen")
        return int(found[1]) > int(found[2])

    def chosen(self) -> list[str]:
        # Phones created before folders could be chosen have them all.
        folders = self.state.get("folders")
        return [] if folders is None else ["--folders", json.dumps(folders)]

    async def recover(self, token: str, *options: str) -> None:
        report = self.folder / "report.json"
        report.unlink(missing_ok=True)
        temporary = self.folder / "tmp"
        temporary.mkdir(exist_ok=True)
        environment = {
            **self.env, "ATM_TOKEN": token, "ATM_ADB": shlex.join(self.inside("adb")), "TMPDIR": str(temporary),
        }  # fmt: skip
        process = await asyncio.create_subprocess_exec(
            sys.executable, str(HERE / "recover.py"), "--server", SERVER, "--backup", self.state["backup"],
            "--report", str(report), *options, *self.chosen(), env=environment, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )  # fmt: skip
        try:
            assert process.stderr
            last = ""
            async for line in process.stderr:
                last = line.decode(errors="replace").strip() or last
                if last.startswith("step: "):
                    self.update(step=last.removeprefix("step: "))
            await process.wait()
        finally:
            await end(process)
            shutil.rmtree(temporary, ignore_errors=True)
        if not report.exists():
            raise Problem(f"Il recupero non è partito: {last[:300]}")
        self.last_used = time.monotonic()
        self.update(report={**(self.state["report"] or {}), **json.loads(report.read_text())}, step=None)

    async def shut_down(self) -> None:
        if self.emulator and self.emulator.returncode is None:
            try:
                # A real power-off: pulling the plug could lose the last things written.
                await self.adb("shell", "reboot", "-p", timeout=15)
            except (Problem, RuntimeError, TimeoutError):
                pass  # The connection may drop before adb hears the answer.
            try:
                await asyncio.wait_for(self.emulator.wait(), 60)
            except TimeoutError:
                log.warning("phone %s did not power off by itself", self.state["id"])
        await self.kill()

    async def kill(self) -> None:
        if self.namespace and self.namespace.returncode is None:
            try:
                await run(*self.inside("adb", "kill-server"), env=self.env, timeout=10)
            except (RuntimeError, TimeoutError):
                pass
        for process in (self.emulator, self.uplink, self.namespace):
            await end(process)
        self.emulator = self.uplink = self.namespace = None

    # --- what the server asks ------------------------------------------------------------------------

    def begin(self, status: str, work: Callable[[], Awaitable[None]], done: str) -> None:
        async def supervise() -> None:
            try:
                await work()
                self.update(status=done, step=None)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                log.exception("phone %s: %s failed", self.state["id"], status)
                await self.kill()
                message = str(error) if isinstance(error, Problem) else f"{type(error).__name__}: {error}"
                self.update(status="failed", step=None, error=message[:1000])

        self.update(status=status, error=None)
        self.task = asyncio.create_task(supervise())

    async def first_start(self, token: str) -> None:
        await self.create()
        self.update(status="starting")
        await self.boot()
        self.update(status="recovering")
        await self.recover(token)

    async def restart(self) -> None:
        await self.shut_down()
        await self.boot()

    async def refresh(self, token: str) -> None:
        """Only files: contacts would be doubled, and applications may have been signed in by hand."""
        try:
            await self.recover(token, "--only", "files")
        except (Problem, RuntimeError, OSError) as error:
            # The phone is still good: whoever uses it must not lose it because of this.
            log.warning("phone %s: refresh failed: %s", self.state["id"], error)
            self.update(error=f"Aggiornamento dei file non riuscito: {error}"[:1000])

    @property
    def idle(self) -> bool:
        return (
            IDLE_MINUTES > 0
            and self.state["status"] == "running"
            and not self.state["step"]
            and not self.viewers
            and time.monotonic() - self.last_used > IDLE_MINUTES * 60
        )

    # --- files ---------------------------------------------------------------------------------------

    async def files(self) -> list[dict[str, Any]]:
        listed = await self.adb(
            "shell", f'cd {SHARED} && for f in *; do [ -f "$f" ] && stat -c "%s %Y %n" "$f"; done; true'
        )
        found = [re.fullmatch(r"(\d+) (\d+) (.+)", line.rstrip("\r")) for line in listed.splitlines()]
        return [{"name": m[3], "size": int(m[1]), "modified_at": int(m[2])} for m in found if m]

    async def receive(self, name: str, content: StreamReader) -> str:
        with tempfile.NamedTemporaryFile(dir=self.folder, prefix="upload-") as temporary:
            size = 0
            async for part in content.iter_chunked(1024**2):
                size += len(part)
                if size > MAX_FILE_BYTES:
                    raise Problem(f"Il file supera {MAX_FILE_BYTES // 1024**2} MB.")
                temporary.write(part)
            temporary.flush()
            taken = {file["name"] for file in await self.files()}
            stem, suffix = Path(name).stem, Path(name).suffix
            free = next(
                n for i in range(10_000) if (n := f"{stem} ({i}){suffix}" if i else name) not in taken
            )
            await self.adb("push", temporary.name, f"{SHARED}/{free}", timeout=600)
        await self.adb(
            "shell", "content call --uri content://media --method scan_volume --arg external_primary"
        )
        self.last_used = time.monotonic()
        return free

    async def interrupt(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def remove(self) -> None:
        await self.interrupt()
        await self.kill()
        shutil.rmtree(self.folder)

    async def answer(self) -> str:
        """Android's answer after a snapshot was loaded, which can leave adb with a dead connection."""
        try:
            return await self.adb("wait-for-device", "shell", "getprop sys.boot_completed", timeout=15)
        except (RuntimeError, TimeoutError) as error:
            log.warning("no answer from Android, restarting adb: %r", error)
            await run(*self.inside("adb", "kill-server"), env=self.env, timeout=10)
            raise

    async def snapshot(self, action: str, name: str) -> None:
        await self.console("avd", "snapshot", action, name)
        if action == "load":
            await self.wait_for(self.answer, "1", 120)
            # The snapshot brings back the clock of when it was taken.
            await self.adb("root")
            await self.adb("wait-for-device", timeout=60)
            await self.adb("shell", f"date @{int(time.time())}")


# --- screen --------------------------------------------------------------------------------------------


def _between(message: dict[str, Any], field: str, low: int, high: int) -> int:
    value = message[field]
    if not isinstance(value, int) or not low <= value <= high:
        raise ValueError(field)
    return value


def control_message(message: dict[str, Any]) -> bytes:
    """Only touches, keys and text go through: the rest of scrcpy's protocol is not offered to browsers."""
    kind = message.get("type")
    if kind == "key":
        action, code = _between(message, "action", 0, 1), _between(message, "code", 1, 400)
        return struct.pack(">BBIII", 0, action, code, 0, _between(message, "meta", 0, 0x7FFFFFFF))
    if kind == "text":
        text = str(message["text"]).encode()
        if not 0 < len(text) <= 300:
            raise ValueError("text")
        return struct.pack(">BI", 1, len(text)) + text
    if kind in ("touch", "scroll"):
        width, height = _between(message, "width", 1, 65535), _between(message, "height", 1, 65535)
        position = struct.pack(
            ">iiHH", _between(message, "x", 0, width), _between(message, "y", 0, height), width, height
        )
        if kind == "scroll":
            lines = max(-16, min(16, float(message["lines"])))
            return struct.pack(">B", 3) + position + struct.pack(">hhI", 0, int(lines / 16 * 32767), 0)
        action, pointer = _between(message, "action", 0, 2), _between(message, "pointer", 0, 9)
        pressure = 0 if action == 1 else 0xFFFF
        return struct.pack(">BBq", 2, action, pointer) + position + struct.pack(">HII", pressure, 0, 0)
    raise ValueError("type")


Stream = tuple[asyncio.StreamReader, asyncio.StreamWriter]


async def packets(video: asyncio.StreamReader) -> AsyncIterator[bytes]:
    """scrcpy's packets as they are: a 12 byte header, then the data. A new size has the header only."""
    if await video.readexactly(4) != b"h264":
        raise RuntimeError("the virtual phone has no H.264 encoder")
    while True:
        header = await video.readexactly(12)
        size = 0 if header[0] & 0x80 else int.from_bytes(header[8:], "big")
        yield header + (await video.readexactly(size) if size else b"")


async def show(phone: Phone, socket: web.WebSocketResponse) -> None:
    session = f"{secrets.randbits(31):08x}"
    with tempfile.TemporaryDirectory(prefix="atm-screen-") as folder:
        path = f"{folder}/socket"
        await phone.adb("forward", f"localfilesystem:{path}", f"localabstract:scrcpy_{session}")
        server = await asyncio.create_subprocess_exec(
            *phone.inside(
                "adb", "-s", "emulator-5554", "shell", "CLASSPATH=/data/local/tmp/scrcpy-server.jar", "app_process",
                "/", "com.genymobile.scrcpy.Server", SCRCPY_VERSION, f"scid={session}", "tunnel_forward=true",
                "audio=false", "control=true", "cleanup=false", "send_device_meta=false", "clipboard_autosync=false",
                "video_codec=h264", "max_size=1280", "max_fps=30", "video_bit_rate=4000000",
            ),
            env=phone.env, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
        )  # fmt: skip
        writers = []
        try:
            for _ in range(150):
                video, writer = await asyncio.open_unix_connection(path)
                # adb accepts the connection before scrcpy is listening: its first byte is the proof.
                if await video.read(1):
                    writers.append(writer)
                    break
                writer.close()
                await asyncio.sleep(0.1)
            else:
                raise RuntimeError("scrcpy did not start")
            _, control = await asyncio.open_unix_connection(path)
            writers.append(control)

            async def send() -> None:
                async for packet in packets(video):
                    await socket.send_bytes(packet)

            async def receive() -> None:
                async for message in socket:
                    if message.type == WSMsgType.TEXT:
                        try:
                            request = json.loads(message.data)
                            if request.get("type") == "rotate":
                                phone.rotate()
                                continue
                            control.write(control_message(request))
                        except (ValueError, KeyError, TypeError, AttributeError):
                            continue
                        await control.drain()

            tasks = [asyncio.create_task(send()), asyncio.create_task(receive())]
            _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            for writer in writers:
                writer.close()
            await end(server)
            try:
                await phone.adb("forward", "--remove", f"localfilesystem:{path}", timeout=10)
            except (Problem, RuntimeError, TimeoutError):
                pass


# --- API -----------------------------------------------------------------------------------------------

PHONES: dict[str, Phone] = {}
routes = web.RouteTableDef()


def find(request: web.Request) -> Phone:
    phone = PHONES.get(request.match_info["id"])
    if phone is None:
        raise web.HTTPNotFound
    return phone


def ready(request: web.Request) -> Phone:
    phone = find(request)
    if phone.state["status"] != "running" or phone.state["step"]:
        raise Problem("Il telefono virtuale deve essere acceso e libero.")
    return phone


def make_room() -> None:
    if sum(phone.active for phone in PHONES.values()) >= MAX_RUNNING:
        raise Problem(f"Sono già accesi {MAX_RUNNING} telefoni virtuali: spegnine uno.")


@routes.get("/status")
async def status(_: web.Request) -> web.Response:
    free = shutil.disk_usage(DATA).free
    return web.json_response({
        "free_disk_bytes": free, "max_running": MAX_RUNNING, "android_api": int(API_LEVEL),
        "idle_minutes": IDLE_MINUTES, "max_files_bytes": max(0, (free - BASE_DISK_MB * 1024**2) * 4 // 13),
        "phones": [phone.state for phone in PHONES.values()],
    })  # fmt: skip


@routes.post("/phones")
async def create(request: web.Request) -> web.Response:
    body = await request.json()
    phone_id, backup = str(uuid.UUID(body["id"])), str(uuid.UUID(body["backup"]))
    if phone_id in PHONES:
        raise web.HTTPConflict
    make_room()
    files_mb = int(body["files_bytes"]) // 1024**2
    disk_mb = BASE_DISK_MB + files_mb * 5 // 4
    # While they are copied the files exist three times: archive, extracted, and inside the phone.
    if shutil.disk_usage(DATA).free // 1024**2 < BASE_DISK_MB + files_mb * 13 // 4:
        raise Problem(
            "Spazio insufficiente sulla macchina dei telefoni virtuali per i file di questo backup."
        )
    folder = DATA / "phones" / phone_id
    folder.mkdir(parents=True)
    phone = PHONES[phone_id] = Phone(folder, {
        "id": phone_id, "backup": backup, "network": bool(body["network"]), "expires_at": body["expires_at"],
        "folders": body["folders"], "disk_mb": disk_mb, "status": "creating", "step": None, "error": None, "report": None, "snapshots": [],
    })  # fmt: skip
    phone.begin("creating", lambda: phone.first_start(body["token"]), "running")
    return web.json_response(phone.state, status=201)


@routes.post("/phones/{id}/start")
async def start(request: web.Request) -> web.Response:
    phone = find(request)
    if phone.active:
        raise Problem("Il telefono virtuale è già acceso.")
    if phone.state["report"] is None:
        raise Problem("Il recupero non è stato completato: elimina questo telefono e creane un altro.")
    make_room()
    phone.begin("starting", phone.boot, "running")
    return web.json_response(phone.state)


@routes.post("/phones/{id}/stop")
async def stop(request: web.Request) -> web.Response:
    phone = find(request)
    if phone.state["status"] != "running":
        raise Problem("Il telefono virtuale non è acceso.")
    phone.begin("stopping", phone.shut_down, "stopped")
    return web.json_response(phone.state)


@routes.post("/phones/{id}/restart")
async def restart(request: web.Request) -> web.Response:
    phone = ready(request)
    phone.begin("starting", phone.restart, "running")
    return web.json_response(phone.state)


@routes.post("/phones/{id}/refresh")
async def refresh(request: web.Request) -> web.Response:
    phone, body = ready(request), await request.json()
    # The archive and the extracted files are on this machine's disk at the same time.
    if shutil.disk_usage(DATA).free < int(body["files_bytes"]) * 3:
        raise Problem(
            "Spazio insufficiente sulla macchina dei telefoni virtuali per i file di questo backup."
        )
    phone.update(backup=str(uuid.UUID(body["backup"])))
    phone.begin("recovering", lambda: phone.refresh(body["token"]), "running")
    return web.json_response(phone.state)


@routes.get("/phones/{id}/files")
async def list_files(request: web.Request) -> web.Response:
    return web.json_response(await ready(request).files())


def file_name(request: web.Request) -> str:
    name = request.match_info["name"]
    if name in (".", "..") or "/" in name or not name.isprintable() or len(name.encode()) > 200:
        raise Problem("Nome del file non valido.")
    return name


@routes.put("/phones/{id}/files/{name}")
async def upload(request: web.Request) -> web.Response:
    phone, name = ready(request), file_name(request)
    return web.json_response({"name": await phone.receive(name, request.content)}, status=201)


@routes.get("/phones/{id}/files/{name}")
async def download(request: web.Request) -> web.StreamResponse:
    phone, name = ready(request), file_name(request)
    if name not in {file["name"] for file in await phone.files()}:
        raise web.HTTPNotFound
    with tempfile.TemporaryDirectory(dir=phone.folder, prefix="download-") as folder:
        path = Path(folder) / "file"
        await phone.adb("pull", f"{SHARED}/{name}", str(path), timeout=600)
        answer = web.StreamResponse(headers={"Content-Length": str(path.stat().st_size)})
        await answer.prepare(request)
        with path.open("rb") as content:
            while part := content.read(1024**2):
                await answer.write(part)
    phone.last_used = time.monotonic()
    return answer


@routes.delete("/phones/{id}")
async def delete(request: web.Request) -> web.Response:
    phone = find(request)
    del PHONES[phone.state["id"]]
    await phone.remove()
    return web.Response(status=204)


@routes.post("/phones/{id}/snapshots/{name}/{action:save|load|delete}")
async def snapshot(request: web.Request) -> web.Response:
    phone, name, action = find(request), request.match_info["name"], request.match_info["action"]
    names = phone.state["snapshots"]
    if not SNAPSHOT_NAME.fullmatch(name) or (name in names) == (action == "save"):
        raise Problem("Nome dello snapshot non valido.")
    if phone.state["status"] != "running" or phone.state["step"]:
        raise Problem("Per gli snapshot il telefono virtuale deve essere acceso e libero.")
    if action == "save" and len(names) >= MAX_SNAPSHOTS:
        raise Problem(f"Ogni telefono può avere {MAX_SNAPSHOTS} snapshot: eliminane uno.")
    phone.update(step=f"snapshot_{action}")
    try:
        await phone.snapshot(action, name)
        if action == "save":
            phone.update(snapshots=[*names, name])
        elif action == "delete":
            phone.update(snapshots=[other for other in names if other != name])
    finally:
        phone.update(step=None)
    return web.json_response(phone.state)


@routes.get("/phones/{id}/screen")
async def screen(request: web.Request) -> web.StreamResponse:
    phone = find(request)
    if phone.state["status"] not in ("recovering", "running"):
        raise Problem("Il telefono virtuale non è acceso.")
    socket = web.WebSocketResponse(heartbeat=20, max_msg_size=4096)
    await socket.prepare(request)
    phone.viewers += 1
    try:
        await show(phone, socket)
    except (Problem, RuntimeError, OSError, asyncio.IncompleteReadError, TimeoutError) as error:
        log.warning("screen of %s: %s", phone.state["id"], error)
    finally:
        phone.viewers -= 1
        phone.last_used = time.monotonic()
    await socket.close()
    return socket


@web.middleware
async def guard(
    request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]
) -> web.StreamResponse:
    if not hmac.compare_digest(request.headers.get("Authorization", "").encode(), f"Bearer {TOKEN}".encode()):
        raise web.HTTPUnauthorized
    try:
        return await handler(request)
    except Problem as problem:
        return web.json_response({"detail": str(problem)}, status=409)
    except (KeyError, ValueError, TypeError):
        return web.json_response({"detail": "Richiesta non valida."}, status=400)


# --- life of the service -------------------------------------------------------------------------------


async def prepare() -> None:
    if len(TOKEN) < 32:
        raise SystemExit("ATM_VIRTUAL_TOKEN deve avere almeno 32 caratteri: openssl rand -hex 32")
    if not SERVER:
        raise SystemExit("ATM_SERVER deve essere l'indirizzo del server dei backup.")
    if not os.access("/dev/kvm", os.W_OK):
        raise SystemExit("/dev/kvm non accessibile: senza KVM Android è inutilizzabile.")
    missing = [tool for tool in ("unshare", "nsenter", "ip", "pasta") if not shutil.which(tool)]
    if missing:
        raise SystemExit(f"Programmi mancanti: {', '.join(missing)}")
    (DATA / "phones").mkdir(parents=True, exist_ok=True)
    DATA.chmod(0o700)
    jar = DATA / "scrcpy-server"
    if not jar.exists() or hashlib.sha256(jar.read_bytes()).hexdigest() != SCRCPY_SHA256:
        async with (
            ClientSession(trust_env=True, raise_for_status=True) as client,
            client.get(SCRCPY_URL) as answer,
        ):
            content = await answer.read()
        if hashlib.sha256(content).hexdigest() != SCRCPY_SHA256:
            raise SystemExit("Il server di scrcpy scaricato non è quello atteso.")
        jar.write_bytes(content)
    await run("sdkmanager", "--licenses", stdin=b"y\n" * 50, timeout=300)
    packages = ("emulator", "platform-tools", f"platforms;android-{API_LEVEL}", IMAGE)
    await run("sdkmanager", "--install", *packages, timeout=3600)


def load() -> None:
    for file in (DATA / "phones").glob("*/phone.json"):
        phone = Phone(file.parent, json.loads(file.read_text()))
        if phone.active:
            # Its processes ended with the previous run of this service.
            complete = phone.state["report"] is not None
            message = None if complete else "Il servizio è stato riavviato durante il recupero."
            phone.update(status="stopped" if complete else "failed", step=None, error=message)
        PHONES[phone.state["id"]] = phone


async def watch() -> None:
    while True:
        for phone_id, phone in list(PHONES.items()):
            expires_at = phone.state["expires_at"]
            try:
                if expires_at is not None and expires_at < time.time():
                    log.info("phone %s expired", phone_id)
                    PHONES.pop(phone_id, None)
                    await phone.remove()
                elif (
                    phone.state["status"] == "running"
                    and phone.emulator
                    and phone.emulator.returncode is not None
                ):
                    await phone.kill()
                    phone.update(status="stopped")
                elif phone.idle:
                    log.info("phone %s is idle", phone_id)
                    phone.begin("stopping", phone.shut_down, "stopped")
            except Exception:
                log.exception("phone %s", phone_id)
        await asyncio.sleep(10)


async def lifetime(_: web.Application) -> AsyncIterator[None]:
    await prepare()
    load()
    watcher = asyncio.create_task(watch())
    log.info("ready")
    yield
    watcher.cancel()
    await asyncio.gather(*(phone.interrupt() for phone in PHONES.values()))
    await asyncio.gather(*(phone.shut_down() for phone in PHONES.values()))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    app = web.Application(middlewares=[guard])
    app.add_routes(routes)
    app.cleanup_ctx.append(lifetime)
    host = os.environ.get("ATM_VIRTUAL_BIND", "127.0.0.1")
    port = int(os.environ.get("ATM_VIRTUAL_PORT", "8090"))
    web.run_app(app, host=host, port=port, shutdown_timeout=5)


if __name__ == "__main__":
    main()
