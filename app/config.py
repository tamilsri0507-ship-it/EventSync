"""Application configuration classes for EventSync – Live Workshop Check-In."""

import os
import secrets
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
INSTANCE_DIR = BASE_DIR / "instance"


def _load_or_create_secret_key(instance_path: Path) -> str:
    """Load SECRET_KEY from environment or persist a generated key in instance/."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    instance_path.mkdir(parents=True, exist_ok=True)
    secret_file = instance_path / ".secret_key"
    if secret_file.exists():
        stored = secret_file.read_text(encoding="utf-8").strip()
        if stored:
            return stored

    generated = secrets.token_hex(32)
    secret_file.write_text(generated, encoding="utf-8")
    return generated


class BaseConfig:
    """Shared defaults across all environments."""

    APP_TITLE = "EventSync – Live Workshop Check-In"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "connect_args": {
            "timeout": 15,
            "check_same_thread": False,
        }
    }
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = int(os.environ.get("WTF_CSRF_TIME_LIMIT", "3600"))
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024  # 8 MB max upload
    EXPORTS_DIR = str(INSTANCE_DIR / "exports")
    QR_DIR = str(INSTANCE_DIR / "qrcodes")
    LIVE_POLL_INTERVAL_MS = 3000
    LIVE_STALE_THRESHOLD_MS = 10000


class DevelopmentConfig(BaseConfig):
    """Local development configuration."""

    DEBUG = True
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL",
        f"sqlite:///{(INSTANCE_DIR / 'eventsync.db').as_posix()}",
    )

    @staticmethod
    def init_secret_key() -> str:
        return _load_or_create_secret_key(INSTANCE_DIR)


class TestingConfig(BaseConfig):
    """Isolated test configuration."""

    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "TEST_DATABASE_URL",
        "sqlite:///:memory:",
    )

    @staticmethod
    def init_secret_key() -> str:
        return secrets.token_hex(32)


class ProductionConfig(BaseConfig):
    """Production configuration."""

    DEBUG = False
    SESSION_COOKIE_SECURE = True
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL",
        f"sqlite:///{(INSTANCE_DIR / 'eventsync.db').as_posix()}",
    )

    @staticmethod
    def init_secret_key() -> str:
        return _load_or_create_secret_key(INSTANCE_DIR)


CONFIG_MAP = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}
