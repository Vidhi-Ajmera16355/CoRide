import base64
import hashlib
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

_FORBIDDEN_JWT_SECRETS = {
    "dev-only-secret-change-me-coride-local",
    "secret",
    "changeme",
    "change-me",
    "jwt-secret",
}


def _require_mongodb_url() -> str:
    url = os.getenv("MONGODB_URL", "").strip()
    if not url:
        legacy = os.getenv("DATABASE_URL", "").strip()
        if legacy.startswith(("mongodb://", "mongodb+srv://")):
            url = legacy
    if not url or not url.startswith(("mongodb://", "mongodb+srv://")):
        raise RuntimeError(
            "MONGODB_URL is required and must start with 'mongodb://' or 'mongodb+srv://'."
        )
    return url


def _require_jwt_secret() -> str:
    secret = os.getenv("JWT_SECRET", "").strip()
    if not secret or secret.lower() in _FORBIDDEN_JWT_SECRETS or len(secret) < 32:
        raise RuntimeError(
            "JWT_SECRET is required, must be at least 32 characters, and cannot use a placeholder."
        )
    return secret


def _derive_fernet_key(jwt_secret: str) -> bytes:
    explicit = os.getenv("PHONE_ENCRYPTION_KEY", "").strip()
    if explicit:
        return explicit.encode()
    digest = hashlib.sha256(f"coride-phone-key:{jwt_secret}".encode()).digest()
    return base64.urlsafe_b64encode(digest)


class Settings:
    def __init__(self) -> None:
        self.mongodb_url: str = _require_mongodb_url()
        self.mongodb_db: str = os.getenv("MONGODB_DB", "").strip()
        self.redis_fallback_in_memory: bool = os.getenv(
            "REDIS_FALLBACK_IN_MEMORY", "true"
        ).lower() in ("1", "true", "yes", "on")
        self.redis_url: str = os.getenv("REDIS_URL", "").strip() or "memory://"
        self.jwt_secret: str = _require_jwt_secret()
        self.jwt_algorithm: str = "HS256"
        self.access_expiry_minutes: int = int(os.getenv("ACCESS_EXPIRY_MINUTES", "30"))
        self.refresh_expiry_days: int = int(os.getenv("REFRESH_EXPIRY_DAYS", "14"))
        self.phone_encryption_key: bytes = _derive_fernet_key(self.jwt_secret)
        self.google_client_id: str = os.getenv("GOOGLE_CLIENT_ID", "").strip()
        self.google_client_secret: str = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
        self.cookie_secure: bool = os.getenv("COOKIE_SECURE", "false").lower() in (
            "1", "true", "yes", "on",
        )
        self.cookie_samesite: str = os.getenv("COOKIE_SAMESITE", "lax").strip() or "lax"
        self.cors_origins: list[str] = [
            o.strip()
            for o in os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
            if o.strip()
        ]
        self.admin_emails: set[str] = {
            e.strip().lower()
            for e in os.getenv("ADMIN_EMAILS", "").split(",")
            if e.strip()
        }
        self.h3_resolution: int = 7
        self.h3_k: int = 3
        self.seat_lock_ttl_ms: int = 5000


settings = Settings()

STREAM = "coride_events"
GROUP = "coride_workers"
