"""Virtual phones that show the content of a backup. The work is done by virtualization/orchestrator.py."""

import asyncio
import uuid
from datetime import timedelta
from typing import Annotated, Any, Literal
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import false, func, or_, select
from starlette.background import BackgroundTask
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from atm.api.system import websocket_identity
from atm.config import get_settings
from atm.db import session_scope
from atm.deps import CurrentUser, Db, Writer, audit, readable_devices
from atm.engine.snapshot import versions_at
from atm.models import Backup, BackupStatus, Device, FileVersion, VirtualPhone, utcnow
from atm.notify import notify
from atm.security import issue_jwt

router = APIRouter(prefix="/api/v1/virtual", tags=["virtual"])
# Enough to copy a large backup; the token reads that backup only.
RECOVERY_LIFETIME = timedelta(hours=12)


FolderName = Annotated[str, Field(pattern=r"^[^/\x00-\x1f]{1,255}$")]


class PhoneBody(BaseModel):
    backup_id: uuid.UUID
    name: str = Field(min_length=1, max_length=100)
    # Without it the applications found in the backup cannot reach anything.
    network: bool = False
    # Folders of the shared storage to copy. None is everything, which a large phone would not fit.
    folders: list[Annotated[str, Field(pattern=r"^[^/\x00-\x1f]{1,255}$")]] | None = Field(
        None, max_length=1000
    )
    # None keeps the phone until it is deleted.
    expires_hours: int | None = Field(24, ge=1, le=24 * 30)


def _headers() -> dict[str, str]:
    token = get_settings().virtual_token
    return {"Authorization": f"Bearer {token.get_secret_value() if token else ''}"}


def _address(path: str) -> str:
    base = get_settings().virtual_url
    if base is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Il servizio dei telefoni virtuali non è configurato.")
    return base.rstrip("/") + path


def _silent(exc: httpx.HTTPError) -> HTTPException:
    return HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, "Il servizio dei telefoni virtuali non risponde.")


def _call(method: str, path: str, body: Any = None, timeout: float = 15) -> Any:
    try:
        answer = httpx.request(
            method, _address(path), json=body, headers=_headers(), timeout=timeout, trust_env=False
        )
    except httpx.HTTPError as exc:
        raise _silent(exc) from exc
    _check(answer)
    return answer.json() if answer.content else None


def _check(answer: httpx.Response) -> None:
    if answer.status_code == 409:
        raise HTTPException(status.HTTP_409_CONFLICT, answer.json()["detail"])
    if answer.status_code == 404:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Virtual phone not found")
    if not answer.is_success:
        message = f"Il servizio dei telefoni virtuali ha risposto {answer.status_code}."
        raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, message)


def _owned_phone(phone_id: uuid.UUID, user: Writer, db: Db) -> VirtualPhone:
    phone = db.get(VirtualPhone, phone_id)
    if phone is None or phone.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Virtual phone not found")
    return phone


OwnedPhone = Annotated[VirtualPhone, Depends(_owned_phone)]
SERVICE = ("free_disk_bytes", "max_files_bytes", "max_running", "android_api", "idle_minutes")
STATE = ("status", "step", "error", "report", "snapshots")


@router.get("")
def list_phones(user: CurrentUser, db: Db) -> dict[str, Any]:
    if get_settings().virtual_url is None:
        return {"available": False, "reason": "not_configured", "phones": []}
    rows = db.execute(
        select(VirtualPhone, Backup, Device)
        .join(Backup, Backup.id == VirtualPhone.backup_id)
        .join(Device, Device.id == Backup.device_id)
        .where(VirtualPhone.user_id == user.id)
        .order_by(VirtualPhone.created_at.desc())
    ).all()
    try:
        service = _call("GET", "/status", timeout=5)
    except HTTPException:
        service = None
    states = {phone["id"]: phone for phone in service["phones"]} if service else {}
    unknown: dict[str, Any] = {"status": "missing" if service else "unreachable", "snapshots": []}
    fields = ("id", "name", "network", "folders", "created_at", "expires_at")
    return {
        "available": service is not None,
        "reason": None if service else "unreachable",
        "service": {key: service[key] for key in SERVICE} if service else None,
        "phones": [
            {
                **{field: getattr(phone, field) for field in fields},
                "backup_id": backup.id,
                "backup_seq": backup.seq,
                "backup_at": backup.started_at,
                "device_name": device.name,
                **{key: states.get(str(phone.id), unknown).get(key) for key in STATE},
            }
            for phone, backup, device in rows
        ],
    }


def _files_bytes(db: Db, backup: Backup, folders: list[str] | None) -> int:
    if folders is None:
        chosen: Any = FileVersion.path.startswith("storage/")
    else:
        chosen = or_(
            false(), *(FileVersion.path.startswith(f"storage/{f}/", autoescape=True) for f in folders)
        )
    total = db.scalar(
        select(func.coalesce(func.sum(FileVersion.size), 0)).where(
            versions_at(backup.device_id, backup.seq or 0), chosen
        )
    )
    return int(total or 0)


def _announce(db: Db, phone: VirtualPhone) -> None:
    notify(
        db, "virtual_phone_started", f"Telefono virtuale «{phone.name}» avviato",
        body="Collegato a Internet." if phone.network else "Senza rete.", user_id=phone.user_id,
    )  # fmt: skip


@router.post("", status_code=201)
def create_phone(body: PhoneBody, request: Request, user: Writer, db: Db) -> dict[str, Any]:
    backup = db.scalar(select(Backup).join(Device).where(Backup.id == body.backup_id, readable_devices(user)))
    if backup is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Backup not found")
    if backup.status != BackupStatus.PUBLISHED or backup.seq is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Backup has no available content")
    expires_at = utcnow() + timedelta(hours=body.expires_hours) if body.expires_hours else None
    phone = VirtualPhone(
        user_id=user.id,
        backup_id=backup.id,
        name=body.name,
        network=body.network,
        folders=body.folders,
        expires_at=expires_at,
    )
    db.add(phone)
    db.flush()
    _call("POST", "/phones", {
        "id": str(phone.id), "backup": str(backup.id), "network": body.network,
        "folders": body.folders,
        "files_bytes": _files_bytes(db, backup, body.folders),
        "expires_at": expires_at.timestamp() if expires_at else None,
        "token": issue_jwt("recovery", user.id, RECOVERY_LIFETIME, backup=str(backup.id)),
    })  # fmt: skip
    _announce(db, phone)
    audit(
        db,
        request,
        user.username,
        "virtual_phone_created",
        phone.id,
        backup=str(backup.id),
        network=body.network,
    )
    db.commit()
    return {"id": phone.id}


@router.post("/{phone_id}/refresh", status_code=202)
def refresh_phone(phone: OwnedPhone, request: Request, user: CurrentUser, db: Db) -> None:
    """Files of the newest backup of the same device. Applications and their sessions are left alone."""
    current = db.get_one(Backup, phone.backup_id)
    newest = db.scalar(
        select(Backup)
        .join(Device)
        .where(
            Backup.device_id == current.device_id,
            Backup.status == BackupStatus.PUBLISHED,
            Backup.seq.is_not(None),
            readable_devices(user),
        )
        .order_by(Backup.seq.desc())
        .limit(1)
    )
    if newest is None or newest.id == current.id:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Il telefono virtuale ha già i file dell'ultimo backup."
        )
    _call("POST", f"/phones/{phone.id}/refresh", {
        "backup": str(newest.id), "files_bytes": _files_bytes(db, newest, phone.folders),
        "token": issue_jwt("recovery", user.id, RECOVERY_LIFETIME, backup=str(newest.id)),
    })  # fmt: skip
    phone.backup_id = newest.id
    audit(db, request, user.username, "virtual_phone_refreshed", phone.id, backup=str(newest.id))
    db.commit()


@router.post("/{phone_id}/{action}", status_code=202)
def change_phone(
    phone: OwnedPhone,
    action: Literal["start", "stop", "restart"],
    request: Request,
    user: CurrentUser,
    db: Db,
) -> None:
    _call("POST", f"/phones/{phone.id}/{action}")
    if action != "stop":
        _announce(db, phone)
    audit(db, request, user.username, f"virtual_phone_{action}", phone.id)
    db.commit()


@router.delete("/{phone_id}", status_code=204)
def delete_phone(phone: OwnedPhone, request: Request, user: CurrentUser, db: Db) -> None:
    try:
        # A phone that is writing its disk needs a while to stop.
        _call("DELETE", f"/phones/{phone.id}", timeout=60)
    except HTTPException as exc:
        if exc.status_code != status.HTTP_404_NOT_FOUND:
            raise
    audit(db, request, user.username, "virtual_phone_deleted", phone.id)
    db.delete(phone)
    db.commit()


@router.post("/{phone_id}/snapshots/{name}/{action}", status_code=204)
def snapshot(phone: OwnedPhone, name: str, action: Literal["save", "load", "delete"]) -> None:
    if not name.replace("-", "").isalnum() or not name.isascii():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid snapshot name")
    _call("POST", f"/phones/{phone.id}/snapshots/{name}/{action}", timeout=600)


@router.get("/{phone_id}/files")
def list_files(phone: OwnedPhone) -> Any:
    """What is in the phone's Download folder, the only one used to exchange files."""
    return _call("GET", f"/phones/{phone.id}/files")


@router.put("/{phone_id}/files/{name}", status_code=201)
async def upload_file(phone: OwnedPhone, name: str, request: Request) -> Any:
    url = _address(f"/phones/{phone.id}/files/{quote(name, safe='')}")
    async with httpx.AsyncClient(trust_env=False, timeout=600) as client:
        try:
            answer = await client.put(url, content=request.stream(), headers=_headers())
        except httpx.HTTPError as exc:
            raise _silent(exc) from exc
    _check(answer)
    return answer.json()


@router.get("/{phone_id}/files/{name}")
async def download_file(phone: OwnedPhone, name: str) -> StreamingResponse:
    url = _address(f"/phones/{phone.id}/files/{quote(name, safe='')}")
    client = httpx.AsyncClient(trust_env=False, timeout=600)
    try:
        answer = await client.send(client.build_request("GET", url, headers=_headers()), stream=True)
        if not answer.is_success:
            await answer.aread()
        _check(answer)
    except httpx.HTTPError as exc:
        await client.aclose()
        raise _silent(exc) from exc
    except HTTPException:
        await client.aclose()
        raise
    return StreamingResponse(
        answer.aiter_raw(),
        media_type="application/octet-stream",
        headers={"Content-Length": answer.headers["Content-Length"]},
        background=BackgroundTask(client.aclose),
    )


def _may_watch(phone_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    with session_scope() as db:
        phone = db.get(VirtualPhone, phone_id)
        return phone is not None and phone.user_id == user_id


@router.websocket("/{phone_id}/screen")
async def screen(socket: WebSocket, phone_id: uuid.UUID) -> None:
    """Video to the browser, touches and keys back. The browser never talks to the other machine."""
    identity = await websocket_identity(socket)
    if identity is None:
        return
    base = get_settings().virtual_url
    if base is None or not await run_in_threadpool(_may_watch, phone_id, identity[0]):
        await socket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    url = f"ws{base.rstrip('/').removeprefix('http')}/phones/{phone_id}/screen"

    async def show(phone: Any) -> None:
        async for packet in phone:
            await socket.send_bytes(packet)

    async def control(phone: Any) -> None:
        while True:
            await phone.send(await socket.receive_text())

    try:
        async with connect(url, additional_headers=_headers(), max_size=16 * 1024**2, proxy=None) as phone:
            tasks = [asyncio.create_task(show(phone)), asyncio.create_task(control(phone))]
            # Bounded like the access token: the page reconnects with a fresh one.
            await asyncio.wait(
                tasks,
                timeout=get_settings().access_token_minutes * 60,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    except (OSError, WebSocketException):
        pass
    try:
        await socket.close(code=status.WS_1001_GOING_AWAY)
    except (RuntimeError, WebSocketDisconnect):
        pass  # The browser left first.
