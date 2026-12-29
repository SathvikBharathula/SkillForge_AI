"""Tests for Flask application initialization, database setup, and User model security."""

from __future__ import annotations

import pytest
from sqlalchemy import inspect

from backend import create_app
from backend.extensions import db
from backend.models import User
from backend.models.learning import PLANNED_LEARNING_MODELS
from config import ProductionConfig


@pytest.fixture()
def app():
    """Create an isolated testing Flask application with an in-memory SQLite DB."""
    application = create_app("testing")
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    """Return a Flask test client bound to the isolated test app."""
    return app.test_client()


def test_app_factory_initializes_testing_config(app):
    """Application factory configures testing mode and isolated database."""
    assert app is not None
    assert app.config["TESTING"] is True
    assert app.config["SQLALCHEMY_DATABASE_URI"] == "sqlite:///:memory:"
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
    assert app.config["MAX_CONTENT_LENGTH"] > 0


def test_database_initializes_users_table(app):
    """SQLAlchemy creates the expected users table on initialization."""
    with app.app_context():
        inspector = inspect(db.engine)
        tables = inspector.get_table_names()
        assert "users" in tables

        column_names = {col["name"] for col in inspector.get_columns("users")}
        assert {"id", "username", "email", "password_hash", "created_at"}.issubset(
            column_names
        )


def test_password_hashing_and_verification(app):
    """User passwords are stored as salted hashes, never plain text."""
    raw_password = "StrongPassword123!"
    with app.app_context():
        user_a = User(username="alice_dev", email="alice@example.com")
        user_a.set_password(raw_password)

        user_b = User(username="bob_dev", email="bob@example.com")
        user_b.set_password(raw_password)

        assert user_a.password_hash != raw_password
        assert user_a.password_hash != user_b.password_hash
        assert user_a.check_password(raw_password) is True
        assert user_a.check_password("WrongPassword!") is False

        serialized = user_a.to_dict()
        assert "password_hash" not in serialized
        assert serialized["username"] == "alice_dev"
        assert serialized["email"] == "alice@example.com"


def test_planned_learning_models_documented():
    """Future domain model blueprint lists all expected Phase 2+ entities."""
    assert set(PLANNED_LEARNING_MODELS) == {
        "LearningMaterial",
        "LearningModule",
        "Assessment",
        "AssessmentResult",
        "LearningProgress",
    }


def test_api_error_handlers_return_safe_json(client):
    """Unknown API routes and disallowed methods return JSON errors without tracebacks."""
    not_found = client.get("/api/does-not-exist")
    assert not_found.status_code == 404
    body = not_found.get_json()
    assert body == {
        "status": "error",
        "message": "The requested resource was not found.",
    }

    method_not_allowed = client.post("/api/health")
    assert method_not_allowed.status_code == 405
    method_body = method_not_allowed.get_json()
    assert method_body["status"] == "error"


def test_production_config_requires_secret_key(monkeypatch):
    """ProductionConfig refuses to start without an explicit SECRET_KEY."""
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(ValueError, match="SECRET_KEY"):
        ProductionConfig.validate()


def test_security_headers_are_set(client):
    """Baseline security headers accompany HTTP responses."""
    response = client.get("/api/health")
    assert response.headers.get("X-Content-Type-Options") == "nosniff"
    assert response.headers.get("X-Frame-Options") == "DENY"
    assert response.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
