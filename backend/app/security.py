import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from cryptography.fernet import Fernet, InvalidToken
from passlib.context import CryptContext

from .config import settings

_pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
_fernet = Fernet(settings.phone_encryption_key)


def hash_password(pw: str) -> str:
    return _pwd.hash(pw)


def verify_password(pw: str, hashed: str | None) -> bool:
    if not hashed:
        return False
    return _pwd.verify(pw, hashed)


def create_access_token(
    user_id: str,
    session_id: str | None = None,
    auth_method: str = "password",
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "sid": session_id,
        "am": auth_method,
        "typ": "access",
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_expiry_minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_token(user_id: str, auth_method: str = "password") -> str:
    """Compatibility helper for creating an access token."""
    return create_access_token(user_id=user_id, auth_method=auth_method)


def decode_access_claims(token: str) -> dict:
    """Returns claims dict or raises jwt.PyJWTError."""
    data = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    if data.get("typ") not in (None, "access"):
        raise jwt.InvalidTokenError("Invalid token type")
    return data


def decode_token(token: str) -> str:
    """Returns user id or raises jwt.PyJWTError."""
    return decode_access_claims(token)["sub"]


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def mask_phone(raw: str | None) -> str | None:
    """Masked form: +91-XXXXX-XX99."""
    if not raw:
        return None
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) < 2:
        return None
    return f"+91-XXXXX-XX{digits[-2:]}"


def encrypt_phone(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    return _fernet.encrypt(cleaned.encode()).decode()


def decrypt_phone(token: str | None) -> str | None:
    if not token:
        return None
    try:
        return _fernet.decrypt(token.encode()).decode()
    except InvalidToken:
        return None
