from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time

import jwt
from cryptography.fernet import Fernet, InvalidToken

from backend.app.core.config import get_settings

SESSION_COOKIE = "gitrisk_session"
SESSION_SECONDS = 12 * 3600
_SCRYPT = {"n": 2**15, "r": 8, "p": 1, "maxmem": 64 * 1024 * 1024}


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str) -> bool:
    salt, digest = (base64.b64decode(part) for part in stored.split("$"))
    return hmac.compare_digest(hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT), digest)


DUMMY_HASH = hash_password(secrets.token_hex(8))  # equalizes login time for unknown emails


def sign(purpose: str, claims: dict, seconds: int) -> str:
    now = int(time.time())
    return jwt.encode({**claims, "aud": purpose, "iat": now, "exp": now + seconds}, get_settings().secret_key, "HS256")


def unsign(purpose: str, token: str) -> dict | None:
    try:
        return jwt.decode(token, get_settings().secret_key, ["HS256"], audience=purpose)
    except jwt.PyJWTError:
        return None


def password_mark(password_hash: str) -> str:
    """Ties a session to one password: a new password, or another user who gets a deleted user's id, does not match."""
    return hashlib.sha256(password_hash.encode()).hexdigest()[:16]


def _box() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"server-secrets:" + get_settings().secret_key.encode()).digest()))


def encrypt(text: str) -> str:
    return _box().encrypt(text.encode()).decode()


def decrypt(token: str) -> str | None:
    """None when SECRET_KEY has changed since the value was saved."""
    try:
        return _box().decrypt(token.encode()).decode()
    except InvalidToken:
        return None


def valid_webhook_signature(body: bytes, header: str | None, secret: str) -> bool:
    if not secret or not header:
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), header.encode())
