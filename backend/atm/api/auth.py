"""Local sign-in, OpenID Connect and session handling for the web dashboard."""

import base64
import hashlib
import json
import secrets
import uuid
from datetime import timedelta
from typing import Annotated, Any
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Cookie, Header, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from atm import sessions
from atm.config import get_settings
from atm.deps import CurrentUser, Db, audit, client_ip
from atm.events import get_redis, too_many_attempts
from atm.models import RefreshSession, Role, User
from atm.notify import notify
from atm.security import hash_password, issue_jwt, verify_password

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
COOKIE = "atm_refresh"
COOKIE_PATH = "/api/v1/auth"
OIDC_COOKIE = "atm_oidc"


class LoginBody(BaseModel):
    username: str = Field(max_length=150)
    password: str = Field(max_length=1024)


class TokenResponse(BaseModel):
    access_token: str
    expires_in: int


class UserResponse(BaseModel):
    id: uuid.UUID
    username: str
    email: str | None
    role: str
    local: bool


class PasswordBody(BaseModel):
    current_password: str = Field(max_length=1024)
    new_password: str = Field(min_length=12, max_length=1024)


def _access_token(user: User) -> TokenResponse:
    lifetime = timedelta(minutes=get_settings().access_token_minutes)
    return TokenResponse(
        access_token=issue_jwt("user", user.id, lifetime), expires_in=int(lifetime.total_seconds())
    )


def _set_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        COOKIE, token, max_age=settings.refresh_token_days * 86400, path=COOKIE_PATH, httponly=True,
        secure=settings.cookie_secure, samesite="strict",
    )  # fmt: skip


def _start_session(db: Session, request: Request, response: Response, user: User) -> None:
    lifetime = timedelta(days=get_settings().refresh_token_days)
    token = sessions.open_session(db, lifetime, user_id=user.id, user_agent=request.headers.get("user-agent"))
    _set_cookie(response, token)
    audit(db, request, user.username, "login")
    if user.role == Role.ADMIN:
        notify(
            db, "admin_login", f"Accesso amministrativo di {user.username}", body=f"Da {client_ip(request)}"
        )


def _require_csrf_header(x_requested_with: Annotated[str | None, Header()] = None) -> None:
    """Endpoints authenticated by the cookie need a header that a cross-site form cannot send."""
    if x_requested_with != "atm":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing X-Requested-With header")


@router.get("/methods")
def methods() -> dict[str, bool]:
    settings = get_settings()
    return {"local": settings.local_login_enabled, "oidc": settings.oidc_enabled}


@router.post("/login")
def login(body: LoginBody, request: Request, response: Response, db: Db) -> TokenResponse:
    settings = get_settings()
    if not settings.local_login_enabled:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Local sign-in is disabled")
    limit = settings.login_attempts_per_minute
    if too_many_attempts(f"login:ip:{client_ip(request)}", limit) or too_many_attempts(
        f"login:user:{hashlib.sha256(body.username.lower().encode()).hexdigest()}", limit
    ):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts, retry in a minute")
    user = db.scalar(select(User).where(User.username == body.username))
    if (
        not verify_password(body.password, user.password_hash if user else None)
        or not user
        or not user.active
    ):
        audit(db, request, body.username, "login_failed")
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong username or password")
    _start_session(db, request, response, user)
    db.commit()
    return _access_token(user)


@router.post("/refresh")
def refresh(
    response: Response,
    db: Db,
    atm_refresh: Annotated[str | None, Cookie()] = None,
    x_requested_with: Annotated[str | None, Header()] = None,
) -> TokenResponse:
    _require_csrf_header(x_requested_with)
    lifetime = timedelta(days=get_settings().refresh_token_days)
    rotated = sessions.rotate(db, atm_refresh, lifetime) if atm_refresh else None
    user = db.get(User, rotated[0].user_id) if rotated and rotated[0].user_id else None
    if rotated is None or user is None or not user.active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired")
    db.commit()
    _set_cookie(response, rotated[1])
    return _access_token(user)


@router.post("/logout", status_code=204)
def logout(
    response: Response,
    db: Db,
    atm_refresh: Annotated[str | None, Cookie()] = None,
    x_requested_with: Annotated[str | None, Header()] = None,
) -> None:
    _require_csrf_header(x_requested_with)
    if atm_refresh:
        sessions.revoke(db, atm_refresh)
        db.commit()
    response.delete_cookie(COOKIE, path=COOKIE_PATH)


@router.get("/me")
def me(user: CurrentUser) -> UserResponse:
    return UserResponse(
        id=user.id, username=user.username, email=user.email, role=user.role, local=bool(user.password_hash)
    )


@router.post("/password", status_code=204)
def change_password(body: PasswordBody, request: Request, user: CurrentUser, db: Db) -> None:
    if too_many_attempts(f"password:{user.id}", get_settings().login_attempts_per_minute):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts, retry in a minute")
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Current password is wrong")
    user.password_hash = hash_password(body.new_password)
    sessions.revoke_all(db, user_id=user.id)
    audit(db, request, user.username, "password_changed")
    db.commit()


@router.get("/sessions")
def list_sessions(user: CurrentUser, db: Db) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(RefreshSession)
        .where(RefreshSession.user_id == user.id, RefreshSession.revoked_at.is_(None))
        .order_by(RefreshSession.created_at.desc())
    )
    return [{"id": row.id, "created_at": row.created_at, "user_agent": row.user_agent} for row in rows]


# --- OpenID Connect (authorization code flow with PKCE) ----------------------------------------------


def _discover() -> dict[str, Any]:
    issuer = (get_settings().oidc_issuer or "").rstrip("/")
    try:
        response = httpx.get(f"{issuer}/.well-known/openid-configuration", timeout=10)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Identity provider unreachable") from exc
    return response.json()


def _callback_url() -> str:
    return f"{get_settings().public_url.rstrip('/')}/api/v1/auth/oidc/callback"


@router.get("/oidc/login")
def oidc_login() -> RedirectResponse:
    settings = get_settings()
    if not settings.oidc_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Single sign-on is not configured")
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    get_redis().setex(f"atm:oidc:{state}", 600, json.dumps({"nonce": nonce, "verifier": verifier}))
    query = urlencode(
        {
            "response_type": "code",
            "client_id": settings.oidc_client_id,
            "redirect_uri": _callback_url(),
            "scope": "openid profile email",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    response = RedirectResponse(f"{_discover()['authorization_endpoint']}?{query}", status.HTTP_302_FOUND)
    # Ties the callback to this browser. Lax, because the provider's redirect is a cross-site navigation.
    response.set_cookie(
        OIDC_COOKIE, state, max_age=600, path=COOKIE_PATH, httponly=True, secure=settings.cookie_secure,
        samesite="lax",
    )  # fmt: skip
    return response


def _oidc_claims(code: str, flow: dict[str, str]) -> dict[str, Any]:
    settings = get_settings()
    configuration = _discover()
    secret = settings.oidc_client_secret.get_secret_value() if settings.oidc_client_secret else None
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": _callback_url(),
        "client_id": settings.oidc_client_id,
        "code_verifier": flow["verifier"],
    }
    if secret:
        data["client_secret"] = secret
    try:
        response = httpx.post(configuration["token_endpoint"], data=data, timeout=10)
        response.raise_for_status()
        token = response.json()["id_token"]
        keys = httpx.get(configuration["jwks_uri"], timeout=10)
        keys.raise_for_status()
        key_id = jwt.get_unverified_header(token).get("kid")
        candidates = [
            key for key in jwt.PyJWKSet.from_dict(keys.json()).keys if key_id is None or key.key_id == key_id
        ]
        claims = jwt.decode(
            token,
            candidates[0].key,
            # Only asymmetric algorithms: the provider must sign with its key pair.
            algorithms=["RS256", "ES256", "PS256"],
            audience=settings.oidc_client_id,
            issuer=configuration["issuer"],
            options={"require": ["exp", "sub", "nonce"]},
        )
    except (httpx.HTTPError, jwt.PyJWTError, KeyError, IndexError) as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Identity provider answer not valid") from exc
    if not secrets.compare_digest(str(claims["nonce"]), flow["nonce"]):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Identity provider answer not valid")
    return claims


@router.get("/oidc/callback")
def oidc_callback(
    request: Request,
    db: Db,
    code: str = "",
    state: str = "",
    atm_oidc: Annotated[str | None, Cookie()] = None,
) -> RedirectResponse:
    settings = get_settings()
    flow = get_redis().getdel(f"atm:oidc:{state}") if state else None
    if not settings.oidc_enabled or not code or not flow or not atm_oidc or atm_oidc != state:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Sign-in expired, start again")
    claims = _oidc_claims(code, json.loads(flow))
    groups = claims.get("groups") or []
    if settings.oidc_allowed_group and settings.oidc_allowed_group not in groups:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account not allowed")
    role = (
        Role.ADMIN if settings.oidc_admin_group in groups
        else Role.READONLY if settings.oidc_readonly_group in groups
        else Role.USER
    )  # fmt: skip
    user = db.scalar(select(User).where(User.oidc_subject == claims["sub"]))
    if user is None:
        # Never attach to an existing local account by name or e-mail: that would allow a takeover.
        base = str(claims.get("preferred_username") or claims.get("email") or claims["sub"])[:130]
        taken = db.scalar(select(User.id).where(User.username == base))
        user = User(username=f"{base}-{secrets.token_hex(3)}" if taken else base, oidc_subject=claims["sub"])
        db.add(user)
    user.role, user.email = role, claims.get("email")
    db.flush()
    if user.active is False:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account disabled")
    response = RedirectResponse("/", status.HTTP_302_FOUND)
    _start_session(db, request, response, user)
    db.commit()
    response.delete_cookie(OIDC_COOKIE, path=COOKIE_PATH)
    return response
