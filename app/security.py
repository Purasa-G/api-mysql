import hashlib
import hmac
import json
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.settings import setting

_passwords = PasswordHasher()
_dummy_hash = _passwords.hash(secrets.token_urlsafe(24))


def password_hash(password: str) -> str:
    return _passwords.hash(password)


def password_matches(stored: str | None, password: str) -> bool:
    try:
        return _passwords.verify(stored or _dummy_hash, password) and stored is not None
    except (VerificationError, InvalidHashError):
        return False


def token_digest(value: str) -> bytes:
    return hmac.digest(setting("TOKEN_SECRET").encode(), value.encode(), "sha256")


def new_token(prefix: str) -> tuple[str, str, bytes]:
    secret = f"{prefix}_{secrets.token_urlsafe(32)}"
    return secret, secret[:12], token_digest(secret)


def new_session_token() -> str:
    return secrets.token_urlsafe(24)


def payload_digest(payload: dict) -> bytes:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).digest()
