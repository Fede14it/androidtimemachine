"""The companion's own updates: the server fetches a release once, and the phones take it from here.

Phones never contact GitHub. Android accepts an update only if it is signed with the key of the installed app,
so a server that hands out something else cannot replace it.
"""

import hashlib
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path

import httpx
from pydantic import BaseModel, Field, ValidationError

from atm.config import get_settings

log = logging.getLogger(__name__)

CHECK_EVERY_SECONDS = 3600
ASSET = "android-time-machine.apk"
# The releases of the server have tags of their own, and are never marked as the latest.
TAG = re.compile(r"app-v(\d{1,3})\.(\d{1,3})\.(\d{1,3})")
MAX_BYTES = 300 * 1024**2


class AppRelease(BaseModel):
    version_code: int = Field(gt=0)
    version_name: str = Field(max_length=50)
    size: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def version_code(major: int, minor: int, build: int) -> int:
    """The same formula as in android/app/build.gradle.kts."""
    return major * 1_000_000 + minor * 1000 + build


def _folder() -> Path:
    return get_settings().data_dir / "companion"


def package_path(release: AppRelease) -> Path:
    # Named after its content: a phone that is downloading keeps its own while a newer one arrives.
    return _folder() / f"{release.sha256}.apk"


def current() -> AppRelease | None:
    """What the phones are offered, or None. The description is written last, when the package is complete."""
    try:
        release = AppRelease.model_validate_json((_folder() / "release.json").read_text())
        return release if package_path(release).stat().st_size == release.size else None
    except FileNotFoundError:
        return None
    except (OSError, ValidationError) as exc:
        log.error("the app release on disk is not readable: %s", exc)
        return None


def publish(package: Path, code: int, name: str) -> AppRelease:
    """Offer a package to the phones. `package` must be in the folder of the releases, and is moved."""
    with package.open("rb") as file:
        sha256 = hashlib.file_digest(file, "sha256").hexdigest()
    release = AppRelease(version_code=code, version_name=name, size=package.stat().st_size, sha256=sha256)
    previous = current()
    os.replace(package, package_path(release))
    description = _folder() / "release.json.part"
    description.write_text(release.model_dump_json())
    os.replace(description, _folder() / "release.json")
    keep = {release.sha256, previous.sha256 if previous else None}
    for old in _folder().glob("*.apk"):
        if old.stem not in keep:
            old.unlink(missing_ok=True)
    return release


def fetch() -> AppRelease | None:
    """Download the latest release if it is newer than the one here. Returns it only when it is new."""
    settings = get_settings()
    if settings.github_repository is None:
        return None
    headers = {"X-GitHub-Api-Version": "2022-11-28"}
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token.get_secret_value()}"
    # Following a redirect to another host, httpx leaves the token out.
    with httpx.Client(headers=headers, timeout=30, follow_redirects=True) as http:
        answer = http.get(f"{settings.github_api}/repos/{settings.github_repository}/releases/latest")
        if answer.status_code == 404:
            # No release yet, or a private repository without a token: GitHub does not tell them apart.
            log.info("no app release found in %s", settings.github_repository)
            return None
        latest = answer.raise_for_status().json()
        match = TAG.fullmatch(latest["tag_name"])
        asset = next((item for item in latest["assets"] if item["name"] == ASSET), None)
        if match is None or asset is None:
            log.warning("the latest release, %s, has no app", latest["tag_name"])
            return None
        code = version_code(*map(int, match.groups()))
        here = current()
        if here and here.version_code >= code:
            return None
        if asset["size"] > MAX_BYTES or shutil.disk_usage(settings.data_dir).free < 2 * asset["size"]:
            log.error("no room for the app release, %d bytes", asset["size"])
            return None
        _folder().mkdir(parents=True, exist_ok=True)
        partial = _folder() / "download.part"
        try:
            digest, received = hashlib.sha256(), 0
            with (
                http.stream("GET", asset["url"], headers={"Accept": "application/octet-stream"}) as download,
                partial.open("wb") as output,
            ):
                download.raise_for_status()
                for chunk in download.iter_bytes(1024**2):
                    received += len(chunk)
                    if received > asset["size"]:
                        break
                    digest.update(chunk)
                    output.write(chunk)
            expected = asset.get("digest") or f"sha256:{digest.hexdigest()}"
            if received != asset["size"] or f"sha256:{digest.hexdigest()}" != expected:
                raise ValueError("the app release was damaged in transit")
            return publish(partial, code, ".".join(match.groups()))
        finally:
            partial.unlink(missing_ok=True)


_next_check = 0.0


def check_if_due() -> AppRelease | None:
    """Called at every round of the housekeeping. A failure waits for the next check, like everything else."""
    global _next_check
    if time.monotonic() < _next_check:
        return None
    _next_check = time.monotonic() + CHECK_EVERY_SECONDS
    try:
        return fetch()
    except (httpx.HTTPError, OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        log.warning("cannot look for app releases: %s", exc)
        return None
