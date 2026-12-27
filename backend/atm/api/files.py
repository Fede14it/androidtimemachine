"""Browsing, previews and downloads. Content is always verified before it is sent."""

import json
import mimetypes
import uuid
from collections.abc import Iterator
from datetime import timedelta
from enum import IntEnum
from io import BytesIO
from pathlib import Path
from typing import IO, Annotated, Any, Literal

import zipstream
from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import FileResponse, Response, StreamingResponse
from PIL import ExifTags, Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from atm.api import schemas
from atm.api.restores import selected_files
from atm.config import get_settings
from atm.db import session_scope
from atm.deps import CurrentUser, Db, PublishedBackup, ReadableVersion
from atm.engine import store
from atm.engine.snapshot import versions_at
from atm.events import get_redis
from atm.models import Backup, BackupStatus, FileVersion
from atm.security import decode_jwt, issue_jwt, new_token

router = APIRouter(prefix="/api/v1", tags=["files"])

register_heif_opener()
Image.MAX_IMAGE_PIXELS = 250_000_000  # 200 megapixel phone cameras, but no decompression bombs.

IMAGE_EXTENSIONS = ("jpg", "jpeg", "png", "gif", "webp", "heic", "heif", "bmp")
VIDEO_EXTENSIONS = ("mp4", "mov", "webm", "mkv", "3gp")
# Only these are shown inside the dashboard's origin. Anything else, HTML and SVG above all, could run
# scripts there and is always a download.
INLINE_TYPES = frozenset(
    {
        "image/jpeg", "image/png", "image/gif", "image/webp", "image/bmp", "video/mp4", "video/webm",
        "video/quicktime", "video/3gpp", "audio/mpeg", "audio/mp4", "audio/ogg", "audio/x-wav", "audio/aac",
        "audio/flac", "application/pdf",
    }
)  # fmt: skip


class Folder(BaseModel):
    name: str
    path: str
    file_count: int
    size: int


class Listing(BaseModel):
    path: str
    folders: list[Folder]
    files: list[schemas.FileResponse]
    total_files: int


class VersionEntry(schemas.FileResponse):
    first_backup_id: uuid.UUID
    first_seen_at: Any
    last_seen_at: Any
    current: bool


class SelectionBody(BaseModel):
    paths: list[Annotated[str, Field(min_length=1, max_length=4000)]] = Field(min_length=1, max_length=1000)


class TicketResponse(BaseModel):
    url: str


ZIP_BATCH = 100


class ThumbnailSize(IntEnum):
    """Fixed sizes: an arbitrary one would let a client keep the server busy resizing."""

    SMALL = 320
    LARGE = 1280


PREFETCH_MAX_BYTES = 16 * 1024**2
SortKey = Literal["name", "size", "mtime"]


def _order(sort: SortKey, descending: bool) -> Any:
    column = {"name": func.lower(FileVersion.name), "size": FileVersion.size, "mtime": FileVersion.mtime_ms}[
        sort
    ]
    return column.desc() if descending else column.asc()


@router.get("/backups/{backup_id}/files")
def browse(
    backup: PublishedBackup,
    db: Db,
    path: str = "",
    sort: SortKey = "name",
    descending: bool = False,
    offset: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=2000),
) -> Listing:
    folder = path.strip("/")
    present = versions_at(backup.device_id, backup.seq or 0)
    prefix = f"{folder}/" if folder else ""
    child = func.split_part(func.substr(FileVersion.path, len(prefix) + 1), "/", 1).label("child")
    folders = db.execute(
        select(child, func.count(), func.sum(FileVersion.size))
        .where(
            present,
            FileVersion.path.startswith(prefix, autoescape=True),
            func.strpos(func.substr(FileVersion.path, len(prefix) + 1), "/") > 0,
        )
        .group_by(child)
        .order_by(child)
    ).all()
    here = (present, FileVersion.parent == folder)
    files = db.scalars(
        select(FileVersion).where(*here).order_by(_order(sort, descending)).offset(offset).limit(limit)
    )
    return Listing(
        path=folder,
        folders=[Folder(name=n, path=prefix + n, file_count=c, size=int(s or 0)) for n, c, s in folders],
        files=[schemas.FileResponse.model_validate(file) for file in files],
        total_files=db.scalar(select(func.count()).select_from(FileVersion).where(*here)) or 0,
    )


@router.get("/backups/{backup_id}/search")
def search(
    backup: PublishedBackup,
    db: Db,
    q: str = Query(min_length=1, max_length=200),
    sort: SortKey = "name",
    descending: bool = False,
    limit: int = Query(200, ge=1, le=1000),
) -> list[schemas.FileResponse]:
    rows = db.scalars(
        select(FileVersion)
        .where(versions_at(backup.device_id, backup.seq or 0), FileVersion.name.icontains(q, autoescape=True))
        .order_by(_order(sort, descending))
        .limit(limit)
    )
    return [schemas.FileResponse.model_validate(row) for row in rows]


@router.get("/backups/{backup_id}/gallery")
def gallery(
    backup: PublishedBackup,
    db: Db,
    q: str = Query("", max_length=200),
    album: str | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(120, ge=1, le=500),
) -> dict[str, Any]:
    """Photos and videos, newest first. An album is the folder that holds them."""
    extension = func.lower(func.substring(FileVersion.name, r"\.([^.]+)$"))
    media = [
        versions_at(backup.device_id, backup.seq or 0),
        extension.in_(IMAGE_EXTENSIONS + VIDEO_EXTENSIONS),
    ]
    albums = db.execute(
        select(FileVersion.parent, func.count()).where(*media).group_by(FileVersion.parent)
        .order_by(func.count().desc())
    ).all()  # fmt: skip
    if q:
        media.append(FileVersion.path.icontains(q, autoescape=True))
    if album is not None:
        media.append(FileVersion.parent == album)
    rows = db.scalars(
        select(FileVersion).where(*media)
        .order_by(FileVersion.mtime_ms.desc(), FileVersion.id).offset(offset).limit(limit)
    )  # fmt: skip
    items = []
    for row in rows:
        suffix = row.name.rpartition(".")[2].lower()
        kind = "video" if suffix in VIDEO_EXTENSIONS else "image"
        items.append({**schemas.FileResponse.model_validate(row).model_dump(), "kind": kind})
    return {
        "items": items,
        "total": db.scalar(select(func.count()).select_from(FileVersion).where(*media)) or 0,
        "albums": [{"path": path, "name": path.rpartition("/")[2], "count": count} for path, count in albums],
    }


@router.get("/files/{version_id}/versions")
def file_history(version: ReadableVersion, db: Db) -> list[VersionEntry]:
    backups = {
        backup.seq: backup
        for backup in db.scalars(
            select(Backup).where(
                Backup.device_id == version.device_id, Backup.status == BackupStatus.PUBLISHED
            )
        )
        if backup.seq is not None
    }
    result = []
    for row in db.scalars(
        select(FileVersion)
        .where(FileVersion.device_id == version.device_id, FileVersion.path == version.path)
        .order_by(FileVersion.first_seq.desc())
    ):
        holding = [
            seq for seq in backups if row.first_seq <= seq and (row.last_seq is None or seq <= row.last_seq)
        ]
        if holding:
            first, last = backups[min(holding)], backups[max(holding)]
            result.append(
                VersionEntry(
                    **schemas.FileResponse.model_validate(row).model_dump(),
                    first_backup_id=first.id,
                    first_seen_at=first.started_at,
                    last_seen_at=last.started_at,
                    current=row.last_seq is None,
                )
            )
    return result


# --- content -----------------------------------------------------------------------------------------


def _verified(db: Session, version: FileVersion) -> Path:
    try:
        return store.materialize(db, version)
    except store.CorruptContentError as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "The stored copy of this file is damaged"
        ) from exc
    except store.ContentUnavailableError as exc:
        raise HTTPException(status.HTTP_410_GONE, "No backup holds this version any more") from exc


@router.post("/files/{version_id}/ticket")
def download_ticket(version: ReadableVersion, user: CurrentUser) -> TicketResponse:
    """A short-lived link for <video> and downloads, which cannot send an Authorization header."""
    lifetime = timedelta(minutes=get_settings().download_ticket_minutes)
    ticket = issue_jwt("file", user.id, lifetime, version=version.id)
    return TicketResponse(url=f"/api/v1/content/{ticket}")


@router.post("/backups/{backup_id}/zip-ticket")
def zip_ticket(body: SelectionBody, backup: PublishedBackup, user: CurrentUser, db: Db) -> TicketResponse:
    if not selected_files(db, backup, body.paths):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The selection contains no files")
    # A long selection does not fit in a URL, so only a reference to it goes there.
    ticket = new_token()
    get_redis().setex(
        f"atm:zip:{ticket}",
        get_settings().download_ticket_minutes * 60,
        json.dumps({"backup": str(backup.id), "paths": body.paths}),
    )
    return TicketResponse(url=f"/api/v1/archive?ticket={ticket}")


@router.get("/content/{ticket}")
def content(ticket: str, db: Db, download: bool = False) -> FileResponse:
    claims = decode_jwt("file", ticket)
    version = db.get(FileVersion, claims["version"]) if claims else None
    if version is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Link expired")
    media_type = mimetypes.guess_type(version.name)[0] or "application/octet-stream"
    inline = not download and media_type in INLINE_TYPES
    return FileResponse(
        _verified(db, version),
        media_type=media_type if inline else "application/octet-stream",
        filename=version.name,
        content_disposition_type="inline" if inline else "attachment",
        headers={"Cache-Control": "private, no-store"},
    )


def _chunks(handle: IO[bytes]) -> Iterator[bytes]:
    while chunk := handle.read(1024 * 1024):
        yield chunk


@router.get("/archive")
def archive(ticket: str, db: Db) -> StreamingResponse:
    selection = get_redis().get(f"atm:zip:{ticket}")
    claims = json.loads(selection) if selection else None  # type: ignore[arg-type]
    backup = db.get(Backup, uuid.UUID(claims["backup"])) if claims else None
    if claims is None or backup is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Link expired")
    version_ids = [file.id for file in selected_files(db, backup, claims["paths"])]

    def stream() -> Iterator[bytes]:
        output = zipstream.ZipStream(compress_type=zipstream.ZIP_STORED)
        errors: list[str] = []
        for index, version_id in enumerate(version_ids):
            with session_scope() as session:
                if index % ZIP_BATCH == 0:
                    ahead = [session.get(FileVersion, i) for i in version_ids[index : index + ZIP_BATCH]]
                    store.prefetch(session, [v for v in ahead if v and v.size <= PREFETCH_MAX_BYTES])
                version = session.get(FileVersion, version_id)
                if version is None:
                    continue
                try:
                    source = store.materialize(session, version)
                except (store.CorruptContentError, store.ContentUnavailableError) as exc:
                    errors.append(f"{version.path}: {exc}")
                    continue
                # Keep a handle: the cache may evict the file while the browser is still downloading.
                with source.open("rb") as handle:
                    output.add(_chunks(handle), version.path)
                    yield from output.all_files()
        if errors:
            output.add("\n".join(errors), "FILE_NON_RECUPERATI.txt")
        yield from output.finalize()

    name = f"backup-{backup.seq}.zip"
    return StreamingResponse(
        stream(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


def _prefetch_neighbours(db: Session, version: FileVersion) -> None:
    """A gallery page asks for its thumbnails one by one: extract the photos around this one together."""
    rows = db.scalars(
        select(FileVersion)
        .where(
            FileVersion.device_id == version.device_id,
            FileVersion.mtime_ms <= version.mtime_ms,
            FileVersion.size <= PREFETCH_MAX_BYTES,
            func.lower(func.substring(FileVersion.name, r"\.([^.]+)$")).in_(IMAGE_EXTENSIONS),
        )
        .order_by(FileVersion.mtime_ms.desc())
        .limit(40)
    )
    store.prefetch(db, list(rows))


@router.get("/files/{version_id}/thumbnail")
def thumbnail(version: ReadableVersion, db: Db, size: ThumbnailSize = ThumbnailSize.SMALL) -> Response:
    if version.name.rpartition(".")[2].lower() not in IMAGE_EXTENSIONS:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "No preview for this type of file")
    _prefetch_neighbours(db, version)
    try:
        with Image.open(_verified(db, version)) as image:
            image.draft("RGB", (size, size))  # Lets libjpeg decode large photos at reduced size.
            preview = ImageOps.exif_transpose(image)
            preview.thumbnail((size, size))
            buffer = BytesIO()
            preview.convert("RGB").save(buffer, "WEBP", quality=80)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Image cannot be decoded") from exc
    return Response(
        buffer.getvalue(), media_type="image/webp", headers={"Cache-Control": "private, max-age=3600"}
    )


@router.get("/files/{version_id}/exif")
def exif(version: ReadableVersion, db: Db) -> dict[str, Any]:
    if version.name.rpartition(".")[2].lower() not in IMAGE_EXTENSIONS:
        return {}
    try:
        with Image.open(_verified(db, version)) as image:
            result: dict[str, Any] = {"width": image.width, "height": image.height, "format": image.format}
            data = image.getexif()
            tags = {**data, **data.get_ifd(ExifTags.IFD.Exif)}
            gps = data.get_ifd(ExifTags.IFD.GPSInfo)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return {}
    wanted = {
        "Make", "Model", "LensModel", "DateTimeOriginal", "ExposureTime", "FNumber", "ISOSpeedRatings",
        "FocalLength", "Software",
    }  # fmt: skip
    for tag, value in tags.items():
        name = ExifTags.TAGS.get(tag)
        if name in wanted:
            result[name] = str(value).strip("\x00 ")
    try:
        latitude, longitude = (
            sum(float(part) / 60**index for index, part in enumerate(gps[key]))
            * (-1 if gps[ref] in "SW" else 1)
            for ref, key in ((1, 2), (3, 4))
        )
        result["latitude"], result["longitude"] = round(latitude, 6), round(longitude, 6)
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        pass
    return result
