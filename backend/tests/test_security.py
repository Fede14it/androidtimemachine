import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from helpers import Web, app, backup, write

from atm.config import get_settings
from atm.engine.paths import validate_client_path
from atm.models import Role

XHR = {"X-Requested-With": "atm"}


@pytest.mark.parametrize("path", [
    "../etc/passwd", "storage/../x", "/storage/a", "storage//a", "storage", "etc/passwd", "storage/./a",
    ".atm/manifest.json", "storage/a\x00b", "storage/a\nb", "storage/" + "x" * 256, "storage/a/",
])  # fmt: skip
def test_unsafe_paths_are_refused(path: str) -> None:
    with pytest.raises(ValueError):
        validate_client_path(path)


def test_users_cannot_reach_each_other(tmp_path: Path) -> None:
    owner, stranger, administrator = Web(), Web(), Web(Role.ADMIN)
    phone = owner.pair()
    write(tmp_path, {"storage/DCIM/a.jpg": b"privato"})
    done = backup(owner, phone, tmp_path)
    device, file = phone.state["device_id"], owner.files(done["id"], "storage/DCIM")["a.jpg"]["id"]
    for other in (stranger, administrator):
        for path in (f"/devices/{device}", f"/backups/{done['id']}", f"/backups/{done['id']}/files",
                     f"/files/{file}/versions", f"/backups/{done['id']}/contacts"):  # fmt: skip
            assert other.status("GET", path) == 404, path
        assert other.status("POST", f"/files/{file}/ticket") == 404
        assert other.status("DELETE", f"/backups/{done['id']}") == 404
        assert other.ok("GET", "/backups") == []
        assert other.ok("GET", "/overview")["versions"] == 0

    owner.ok("POST", f"/devices/{device}/shares", json={"username": stranger.username})
    assert stranger.content(file) == b"privato"
    assert stranger.status("DELETE", f"/backups/{done['id']}") == 404
    assert stranger.status("POST", f"/devices/{device}/revoke") == 404


def test_read_only_accounts_cannot_write() -> None:
    reader = Web(Role.READONLY)
    assert reader.status("POST", "/devices/enrollments") == 403
    assert reader.status("GET", "/users") == 403


def test_device_and_user_tokens_are_not_interchangeable() -> None:
    web = Web()
    phone = web.pair()
    assert (
        phone.http.get("/api/v1/devices", headers={"Authorization": f"Bearer {phone._access}"}).status_code
        == 401
    )
    answer = web.http.get("/api/device/v1/status")
    assert answer.status_code == 401


def test_refresh_rotation() -> None:
    web = Web()
    first = web.http.cookies["atm_refresh"]
    refresh = "/api/v1/auth/refresh"
    assert web.http.post(refresh).status_code == 403  # No CSRF header.

    def use(token: str) -> httpx.Response:
        client = TestClient(app)
        return client.post(refresh, headers={**XHR, "Cookie": f"atm_refresh={token}"})

    second = use(first).cookies["atm_refresh"]
    recovered = use(first).cookies["atm_refresh"]  # The answer with `second` was lost.
    assert use(second).status_code == 401
    assert use(recovered).status_code == 200
    assert use(first).status_code == 401


def test_logout_revokes_the_session() -> None:
    web = Web()
    token = web.http.cookies["atm_refresh"]
    assert web.http.post("/api/v1/auth/logout", headers=XHR).status_code == 204
    answer = TestClient(app).post("/api/v1/auth/refresh", headers={**XHR, "Cookie": f"atm_refresh={token}"})
    assert answer.status_code == 401


def test_login_rate_limit() -> None:
    client = TestClient(app)
    codes = [
        client.post("/api/v1/auth/login", json={"username": "x", "password": "y"}).status_code
        for _ in range(6)
    ]
    assert codes == [401] * 5 + [429]


def test_downloads_never_run_in_the_dashboard_origin(tmp_path: Path) -> None:
    web = Web()
    write(
        tmp_path,
        {"storage/Download/evil.html": b"<script>1</script>", "storage/Download/evil.svg": b"<svg/>"},
    )
    done = backup(web, web.pair(), tmp_path)
    for file in web.files(done["id"], "storage/Download").values():
        answer = TestClient(app).get(web.ok("POST", f"/files/{file['id']}/ticket")["url"])
        assert answer.headers["content-disposition"].startswith("attachment")
        assert answer.headers["content-type"] == "application/octet-stream"
    assert TestClient(app).get("/api/v1/content/not-a-ticket").status_code == 401


def test_live_events_need_a_token() -> None:
    web = Web()
    token = web.http.headers["Authorization"].removeprefix("Bearer ")
    with TestClient(app).websocket_connect("/api/v1/ws") as socket:
        socket.send_text(token)
        assert socket.receive_json() == {"kind": "ready"}
        web.pair(approve=False)
        assert socket.receive_json()["kind"] in ("device", "notification")
    with TestClient(app).websocket_connect("/api/v1/ws") as socket:
        socket.send_text("wrong")
        assert socket.receive()["type"] == "websocket.close"


# --- OpenID Connect, against an identity provider that really signs tokens ---------------------------

ISSUER = "https://sso.test/application/o/atm/"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    settings = get_settings()
    monkeypatch.setattr(settings, "oidc_issuer", ISSUER)
    monkeypatch.setattr(settings, "oidc_client_id", "atm")
    claims: dict[str, Any] = {"sub": "authentik-1", "preferred_username": "federata", "groups": []}
    endpoints = {"issuer": ISSUER, "authorization_endpoint": "https://sso.test/authorize",
                 "token_endpoint": "https://sso.test/token", "jwks_uri": "https://sso.test/jwks"}  # fmt: skip

    def get(url: str, **_: Any) -> httpx.Response:
        body: Any = endpoints
        if url.endswith("/jwks"):
            jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
            body = {"keys": [{**jwk, "kid": "k", "alg": "RS256", "use": "sig"}]}
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))

    def post(url: str, data: dict[str, str], **_: Any) -> httpx.Response:
        assert data["code_verifier"]
        now = int(time.time())
        payload = {"iss": ISSUER, "aud": "atm", "iat": now, "exp": now + 60, **claims}
        key = claims.pop("_key", KEY)
        payload.pop("_key", None)
        token = jwt.encode(payload, key, algorithm="RS256", headers={"kid": "k"})
        return httpx.Response(200, json={"id_token": token}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(httpx, "post", post)
    return claims


def _sign_in(client: TestClient, claims: dict[str, Any], **override: Any) -> httpx.Response:
    start = client.get("/api/v1/auth/oidc/login", follow_redirects=False)
    query = parse_qs(urlsplit(start.headers["location"]).query)
    assert query["code_challenge_method"] == ["S256"]
    claims["nonce"] = query["nonce"][0]
    claims |= override
    return client.get(
        "/api/v1/auth/oidc/callback", params={"code": "c", "state": query["state"][0]}, follow_redirects=False
    )


def test_oidc_sign_in_maps_groups_to_roles(provider: dict[str, Any]) -> None:
    client = TestClient(app)
    assert _sign_in(client, provider, groups=["atm-admins"]).status_code == 302
    token = client.post("/api/v1/auth/refresh", headers=XHR).json()["access_token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert (me["username"], me["role"]) == ("federata", "admin")


def test_oidc_refuses_forged_answers(provider: dict[str, Any]) -> None:
    forged = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert _sign_in(TestClient(app), provider, _key=forged).status_code == 401
    assert _sign_in(TestClient(app), provider, nonce="other").status_code == 401
    assert _sign_in(TestClient(app), provider, aud="another-app").status_code == 401
    # A callback in a browser that did not start the flow.
    start = TestClient(app).get("/api/v1/auth/oidc/login", follow_redirects=False)
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    assert (
        TestClient(app).get("/api/v1/auth/oidc/callback", params={"code": "c", "state": state}).status_code
        == 400
    )


def test_oidc_never_takes_over_a_local_account(provider: dict[str, Any]) -> None:
    local = Web()
    client = TestClient(app)
    _sign_in(client, provider, sub="another", preferred_username=local.username)
    token = client.post("/api/v1/auth/refresh", headers=XHR).json()["access_token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["username"].startswith(f"{local.username}-")
