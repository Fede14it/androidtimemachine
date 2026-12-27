"""Rotating refresh tokens, shared by browsers and phones."""

import uuid
from datetime import timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from atm.models import RefreshSession, utcnow
from atm.security import hash_token, new_token


def open_session(
    db: Session,
    lifetime: timedelta,
    *,
    user_id: uuid.UUID | None = None,
    device_id: uuid.UUID | None = None,
    user_agent: str | None = None,
) -> str:
    token = new_token()
    db.add(
        RefreshSession(
            user_id=user_id,
            device_id=device_id,
            current_hash=hash_token(token),
            expires_at=utcnow() + lifetime,
            user_agent=(user_agent or "")[:300] or None,
        )
    )
    return token


def rotate(db: Session, token: str, lifetime: timedelta) -> tuple[RefreshSession, str] | None:
    """Exchange a refresh token for a new one. The caller must commit, also when None is returned."""
    digest = hash_token(token)
    session = db.scalar(
        select(RefreshSession)
        .where(or_(RefreshSession.current_hash == digest, RefreshSession.previous_hash == digest))
        .with_for_update()
    )
    if session is None or session.revoked_at or session.expires_at < utcnow():
        return None
    replacement = new_token()
    if session.current_hash == digest:
        # Presenting the current token proves that the last response arrived: the older one is dead.
        session.previous_hash = digest
    # Otherwise the previous token was presented, and the current one was never used. Either the
    # response was lost or two tabs raced; issue a fresh token and invalidate the unused one. If a
    # thief took it, the victim's next refresh fails and forces a new sign-in.
    session.current_hash = hash_token(replacement)
    session.expires_at = utcnow() + lifetime
    return session, replacement


def revoke(db: Session, token: str) -> None:
    digest = hash_token(token)
    db.execute(
        update(RefreshSession)
        .where(or_(RefreshSession.current_hash == digest, RefreshSession.previous_hash == digest))
        .values(revoked_at=utcnow())
    )


def revoke_all(db: Session, *, user_id: uuid.UUID | None = None, device_id: uuid.UUID | None = None) -> None:
    owner = RefreshSession.user_id == user_id if user_id else RefreshSession.device_id == device_id
    db.execute(
        update(RefreshSession).where(owner, RefreshSession.revoked_at.is_(None)).values(revoked_at=utcnow())
    )
