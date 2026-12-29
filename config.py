"""Configuration classes for the SkillForge AI Flask application."""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
DATABASE_DIR = BASE_DIR / "database"
UPLOAD_DIR = BASE_DIR / "uploads"

# Load environment variables from a local .env file if present.
load_dotenv(BASE_DIR / ".env")


def _build_sqlite_uri(db_path: Path) -> str:
    """Return a cross-platform SQLAlchemy SQLite URI for the given path."""
    return f"sqlite:///{db_path.resolve().as_posix()}"


class BaseConfig:
    """Shared default configuration across all environments."""

    SECRET_KEY = os.environ.get("SECRET_KEY", "skillforge-dev-only-secret-change-in-prod")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL",
        _build_sqlite_uri(DATABASE_DIR / "skillforge.db"),
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Upload directory settings (prepared safely for future PDF/material uploads)
    UPLOAD_FOLDER = str(UPLOAD_DIR)
    ALLOWED_EXTENSIONS = frozenset({"pdf", "txt", "md", "docx"})
    MAX_CONTENT_LENGTH = int(os.environ.get("MAX_CONTENT_LENGTH_MB", "16")) * 1024 * 1024

    # Session security defaults
    SESSION_COOKIE_NAME = "skillforge_session"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False
    PERMANENT_SESSION_LIFETIME = timedelta(hours=24)

    # Error handling hygiene
    PROPAGATE_EXCEPTIONS = False
    DEBUG = False
    TESTING = False

    @classmethod
    def validate(cls) -> None:
        """Hook for environment-specific configuration checks."""


class DevelopmentConfig(BaseConfig):
    """Local development configuration."""

    DEBUG = True


class TestingConfig(BaseConfig):
    """Isolated configuration used by the pytest suite."""

    TESTING = True
    DEBUG = False
    SECRET_KEY = "skillforge-test-secret-key"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = False


class ProductionConfig(BaseConfig):
    """Hardened production configuration."""

    DEBUG = False
    SESSION_COOKIE_SECURE = True

    @classmethod
    def validate(cls) -> None:
        secret_key = os.environ.get("SECRET_KEY", "")
        if not secret_key or secret_key == "skillforge-dev-only-secret-change-in-prod":
            raise ValueError(
                "SECRET_KEY environment variable must be set to a strong secret in production."
            )


CONFIG_MAP: dict[str, type[BaseConfig]] = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}
