import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def _resolve_mongodb_url() -> str:
    url = os.getenv("MONGODB_URL", "").strip()
    if url:
        return url
    legacy = os.getenv("DATABASE_URL", "").strip()
    if legacy.startswith(("mongodb://", "mongodb+srv://")):
        return legacy
    return "mongodb://localhost:27017/coride"


class Settings:
    mongodb_url: str = _resolve_mongodb_url()
    mongodb_db: str = os.getenv("MONGODB_DB", "").strip()
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0").strip()
    redis_fallback_in_memory: bool = os.getenv("REDIS_FALLBACK_IN_MEMORY", "true").lower() in (
        "1", "true", "yes", "on",
    )
    jwt_secret: str = os.getenv("JWT_SECRET", "dev-only-secret-change-me-coride-local")
    jwt_algorithm: str = "HS256"
    jwt_expiry_minutes: int = 120
    cors_origins: list[str] = [
        o.strip()
        for o in os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
        if o.strip()
    ]
    h3_resolution: int = 7
    h3_k: int = 3
    seat_lock_ttl_ms: int = 5000
    platform_fee_bps: int = 500  # 5% of each seat fare, in basis points (integer math only)


settings = Settings()

STREAM = "coride_events"
GROUP = "coride_workers"
