"""Structured views over the exports stored in a backup: contacts, messages, calls, applications."""

import io
import json
import zipfile
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from atm.api import schemas
from atm.deps import Db, OtherBackup, PublishedBackup, ReadableVersion
from atm.engine import paths, store
from atm.engine.snapshot import versions_at
from atm.models import Backup, FileVersion
from atm.parsers.contact_diff import compare_contacts
from atm.parsers.vcard import Contact, parse_vcards
from atm.parsers.whatsapp import parse_chat

router = APIRouter(prefix="/api/v1", tags=["data"])

PLAY_STORE = "com.android.vending"
MAX_CHAT_BYTES = 100 * 1024 * 1024


def _version(db: Session, backup: Backup, path: str) -> FileVersion | None:
    return db.scalar(
        select(FileVersion).where(versions_at(backup.device_id, backup.seq or 0), FileVersion.path == path)
    )


def _load[T](
    db: Session, backup: Backup, path: str, parse: Callable[[bytes], T]
) -> tuple[T | None, int | None]:
    """Parsed content and file id, or None when this backup does not include that export."""
    version = _version(db, backup, path)
    if version is None:
        return None, None
    try:
        return parse(store.materialize(db, version).read_bytes()), version.id
    except store.CorruptContentError as exc:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "The stored copy is damaged") from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The export cannot be read") from exc


def _state(backup: Backup, category: str) -> dict[str, Any]:
    """Why data may be absent: the phone states whether the category was included and why not."""
    state = next((c for c in backup.categories if c["category"] == category), None)
    return {"included": bool(state and state["included"]), "reason": state.get("reason") if state else None}


def _contacts(raw: bytes) -> list[Contact]:
    return parse_vcards(raw.decode("utf-8", "replace"))


@router.get("/backups/{backup_id}/contacts")
def contacts(backup: PublishedBackup, db: Db, q: str = Query("", max_length=200)) -> dict[str, Any]:
    parsed, file_id = _load(db, backup, paths.CONTACTS, _contacts)
    needle = q.casefold()
    items = []
    for index, contact in enumerate(parsed or []):
        text = " ".join(
            [contact.name, contact.organization, *(p["value"] for p in contact.phones + contact.emails)]
        )
        if needle in text.casefold():
            items.append({"index": index, **contact.as_dict()})
    items.sort(key=lambda item: item["name"].casefold())
    return {**_state(backup, "contacts"), "file_id": file_id, "total": len(parsed or []), "items": items}


@router.get("/backups/{backup_id}/contacts/{index}/vcf")
def contact_vcf(backup: PublishedBackup, index: int, db: Db) -> Response:
    parsed, _ = _load(db, backup, paths.CONTACTS, _contacts)
    if not parsed or not 0 <= index < len(parsed):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found")
    return Response(
        parsed[index].raw, media_type="text/vcard; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="contatto.vcf"'},
    )  # fmt: skip


@router.get("/backups/{backup_id}/contacts/diff/{other_id}")
def contacts_diff(backup: PublishedBackup, other: OtherBackup, db: Db) -> dict[str, Any]:
    """What changed in the address book going from `other_id` to `backup_id`."""
    after, after_id = _load(db, backup, paths.CONTACTS, _contacts)
    before, before_id = _load(db, other, paths.CONTACTS, _contacts)
    answer: dict[str, Any] = {
        "current": {**_state(backup, "contacts"), "file_id": after_id},
        "previous": {**_state(other, "contacts"), "file_id": before_id},
        "comparison": None,
    }
    # A backup without contacts says nothing about them: it must not look like they were all deleted.
    if after is not None and before is not None:
        answer["comparison"] = compare_contacts(before, after)
    return answer


def _messages(raw: bytes) -> list[dict[str, Any]]:
    return sorted(json.loads(raw)["messages"], key=lambda message: message["date_ms"])


@router.get("/backups/{backup_id}/messages/threads")
def message_threads(backup: PublishedBackup, db: Db, q: str = Query("", max_length=200)) -> dict[str, Any]:
    parsed, file_id = _load(db, backup, paths.MESSAGES, _messages)
    needle = q.casefold()
    threads: dict[str, dict[str, Any]] = {}
    for message in parsed or []:
        key = str(message.get("thread_id") or message.get("address"))
        thread = threads.setdefault(key, {"id": key, "count": 0, "matches": 0, "addresses": []})
        thread["count"] += 1
        thread["last_date_ms"] = message["date_ms"]
        thread["snippet"] = (message.get("body") or "")[:120]
        thread["name"] = message.get("contact_name") or thread.get("name")
        address = message.get("address")
        if address and address not in thread["addresses"]:
            thread["addresses"].append(address)
        haystack = f"{message.get('body') or ''} {address or ''} {message.get('contact_name') or ''}"
        thread["matches"] += needle in haystack.casefold()
    items = [thread for thread in threads.values() if thread["matches"]]
    items.sort(key=lambda thread: thread["last_date_ms"], reverse=True)
    return {**_state(backup, "messages"), "file_id": file_id, "total": len(parsed or []), "items": items}


@router.get("/backups/{backup_id}/messages/threads/{thread_id}")
def message_thread(
    backup: PublishedBackup, thread_id: str, db: Db, offset: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=1000),
) -> dict[str, Any]:  # fmt: skip
    """Messages of a conversation. The offset counts back from the most recent one."""
    parsed, _ = _load(db, backup, paths.MESSAGES, _messages)
    rows = [m for m in parsed or [] if str(m.get("thread_id") or m.get("address")) == thread_id]
    end = max(0, len(rows) - offset)
    return {"total": len(rows), "items": rows[max(0, end - limit) : end]}


@router.get("/backups/{backup_id}/calls")
def calls(backup: PublishedBackup, db: Db) -> dict[str, Any]:
    parsed, file_id = _load(db, backup, paths.CALLS, lambda raw: json.loads(raw)["calls"])
    items = sorted(parsed or [], key=lambda call: call["date_ms"], reverse=True)
    return {**_state(backup, "call_log"), "file_id": file_id, "total": len(items), "items": items[:5000]}


def load_inventory(db: Session, backup: Backup) -> tuple[list[dict[str, Any]] | None, int | None]:
    return _load(db, backup, paths.INVENTORY, lambda raw: json.loads(raw)["apps"])


@router.get("/backups/{backup_id}/apps")
def apps(backup: PublishedBackup, db: Db) -> dict[str, Any]:
    parsed, file_id = load_inventory(db, backup)
    packages: dict[str, int] = {}
    for path, size in db.execute(
        select(FileVersion.path, FileVersion.size).where(
            versions_at(backup.device_id, backup.seq or 0), FileVersion.path.startswith("apks/")
        )
    ):
        name = path.split("/")[1]
        packages[name] = packages.get(name, 0) + size
    items = []
    for app in parsed or []:
        abis = app.get("native_abis") or []
        items.append(
            {
                **app,
                "apk_available": app["package"] in packages,
                "from_play_store": app.get("installer") == PLAY_STORE,
                "apk_bytes": packages.get(app["package"], 0),
                # A normal app cannot read another app's private data, whatever permission it holds.
                "private_data_available": False,
                "runs_on_x86_64": not abis or "x86_64" in abis,
            }
        )
    items.sort(key=lambda app: str(app.get("label") or app["package"]).casefold())
    return {**_state(backup, "app_inventory"), "file_id": file_id, "total": len(items), "items": items}


@router.get("/backups/{backup_id}/whatsapp")
def whatsapp_copies(backup: PublishedBackup, db: Db) -> dict[str, Any]:
    """The encrypted copies of the chats made by WhatsApp. Only WhatsApp can open them."""
    copies = []
    for package, root in paths.WHATSAPP.items():
        # All the files go together: a database can continue in others, and settings are in Backups.
        folders = [f"{root}/Databases", f"{root}/Backups"]
        files = db.scalars(
            select(FileVersion).where(
                versions_at(backup.device_id, backup.seq or 0),
                or_(*[FileVersion.path.startswith(f"{folder}/", autoescape=True) for folder in folders]),
            )
        ).all()
        databases = [f for f in files if f.path.startswith(f"{folders[0]}/msgstore") and f.size]
        if databases:
            copies.append(
                {
                    "package": package,
                    "label": root.rpartition("/")[2],
                    "paths": [
                        folder for folder in folders if any(f.path.startswith(f"{folder}/") for f in files)
                    ],
                    "file_count": len(files),
                    "size": sum(f.size for f in files),
                    "latest_ms": max(f.mtime_ms for f in databases),
                }
            )
    return {**_state(backup, "whatsapp"), "copies": copies}


@router.get("/backups/{backup_id}/chats")
def exported_chats(backup: PublishedBackup, db: Db) -> list[schemas.FileResponse]:
    """Files that look like chats exported by WhatsApp itself."""
    rows = db.scalars(
        select(FileVersion)
        .where(
            versions_at(backup.device_id, backup.seq or 0),
            FileVersion.name.regexp_match(r"(whatsapp|_chat).*\.(txt|zip)$", "i"),
        )
        .order_by(FileVersion.mtime_ms.desc())
        .limit(500)
    )
    return [schemas.FileResponse.model_validate(row) for row in rows]


@router.get("/files/{version_id}/chat")
def read_chat(version: ReadableVersion, db: Db) -> dict[str, Any]:
    if version.size > MAX_CHAT_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Chat export is too large to show")
    raw = store.materialize(db, version).read_bytes()
    if version.name.lower().endswith(".zip"):
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                member = next((i for i in archive.infolist() if i.filename.lower().endswith(".txt")), None)
                if member is None or member.file_size > MAX_CHAT_BYTES:
                    raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No readable chat inside")
                with archive.open(member) as handle:
                    # The size in the header is only a claim: read no more than allowed.
                    raw = handle.read(MAX_CHAT_BYTES)
        except zipfile.BadZipFile as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Damaged archive") from exc
    return {"name": version.name, "messages": parse_chat(raw.decode("utf-8", "replace"))}
