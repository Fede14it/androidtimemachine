"""Password hashing, tokens and secret encryption."""

import base64
import hashlib
import secrets
import uuid
from datetime import timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from atm.config import get_settings
from atm.models import utcnow

_hasher = PasswordHasher()
# Verified when the user does not exist, so that response time does not reveal valid usernames.
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Tokens are random 256-bit values, so a plain digest is enough to store them safely."""
    return hashlib.sha256(token.encode()).hexdigest()


def issue_jwt(purpose: str, subject: uuid.UUID, lifetime: timedelta, **claims: Any) -> str:
    now = utcnow()
    payload = {"aud": purpose, "sub": str(subject), "iat": now, "exp": now + lifetime, **claims}
    return jwt.encode(payload, get_settings().secret_key.get_secret_value(), algorithm="HS256")


def decode_jwt(purpose: str, token: str) -> dict[str, Any] | None:
    """The audience separates user, device and ticket tokens: one is never accepted as another."""
    try:
        return jwt.decode(
            token,
            get_settings().secret_key.get_secret_value(),
            algorithms=["HS256"],
            audience=purpose,
            options={"require": ["exp", "sub", "aud"]},
        )
    except jwt.PyJWTError:
        return None


def _fernet() -> Fernet:
    key = HKDF(SHA256(), 32, salt=None, info=b"atm-secret-encryption-v1").derive(
        get_settings().master_key.get_secret_value().encode()
    )
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt_secret(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode()
