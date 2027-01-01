"""The companion's releases, taken from a local server that answers like GitHub."""

import hashlib
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest
from fastapi.testclient import TestClient
from helpers import Web, app
from pydantic import SecretStr

from atm import app_release
from atm.config import get_settings


class GitHub(BaseHTTPRequestHandler):
    tag = "app-v1.2.3"
    package = b""
    digest: str | None = None
    downloads = 0
    storage_headers: dict[str, str] = {}

    def do_GET(self) -> None:
        kind = type(self)
        host = f"http://{self.headers['Host']}"
        if self.path.startswith("/storage"):
            # Another host, as with GitHub: the token must not reach it.
            kind.downloads += 1
            kind.storage_headers = dict(self.headers)
            return self._answer(200, kind.package)
        if self.headers["Authorization"] != "Bearer gettone":
            return self._answer(404, b"{}")
        if self.path == "/asset":
            assert self.headers["Accept"] == "application/octet-stream"
            self.send_response(302)
            self.send_header("Location", host.replace("127.0.0.1", "localhost") + "/storage")
            self.end_headers()
            return None
        assert self.path == "/repos/prova/progetto/releases/latest"
        asset: dict[str, Any] = {
            "name": app_release.ASSET, "size": len(kind.package), "url": f"{host}/asset",
            "digest": kind.digest or f"sha256:{hashlib.sha256(kind.package).hexdigest()}",
        }  # fmt: skip
        return self._answer(200, json.dumps({"tag_name": kind.tag, "assets": [asset]}).encode())

    def _answer(self, status: int, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: Any) -> None:
        pass


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> Iterator[type[GitHub]]:
    class Repository(GitHub):
        package = b"PK app 1.2.3" * 1000

    server = HTTPServer(("127.0.0.1", 0), Repository)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    settings = get_settings()
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "github_api", f"http://127.0.0.1:{server.server_address[1]}")
    monkeypatch.setattr(settings, "github_repository", "prova/progetto")
    monkeypatch.setattr(settings, "github_token", SecretStr("gettone"))
    yield Repository
    server.shutdown()


def test_release_reaches_the_phones(github: type[GitHub]) -> None:
    release = app_release.fetch()
    assert release is not None
    assert (release.version_name, release.version_code) == ("1.2.3", 1_002_003)
    assert "Authorization" not in github.storage_headers
    assert app_release.fetch() is None and github.downloads == 1  # Already here.

    anyone = TestClient(app)
    answer = anyone.get("/api/v1/app/android-time-machine.apk")
    assert answer.content == github.package
    assert "android-time-machine-1.2.3.apk" in answer.headers["Content-Disposition"]
    assert anyone.get("/api/v1/app").status_code == 401
    assert Web().ok("GET", "/app") == release.model_dump()


def test_only_newer_and_whole_releases_are_offered(github: type[GitHub]) -> None:
    first = app_release.fetch()
    github.tag, github.package = "app-v1.2.2", b"PK older"
    assert app_release.fetch() is None
    github.tag = "server-v9.0.0"
    assert app_release.fetch() is None
    github.tag, github.digest = "app-v1.10.0", "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="damaged"):
        app_release.fetch()
    assert app_release.current() == first
    github.digest = None
    newer = app_release.fetch()
    assert newer is not None and newer.version_code == 1_010_000
    assert newer == app_release.current()


def test_without_releases(github: type[GitHub], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "github_token", None)
    assert app_release.fetch() is None
    monkeypatch.setattr(get_settings(), "github_repository", None)
    assert app_release.fetch() is None
    assert TestClient(app).get("/api/v1/app/android-time-machine.apk").status_code == 404
    assert Web().ok("GET", "/app") is None
