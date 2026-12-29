"""Tests for API endpoints, authentication protection, and HTML page routes."""

from __future__ import annotations

import pytest

from backend import create_app
from backend.extensions import db
from backend.models import User


@pytest.fixture()
def app():
    """Create a fresh isolated Flask app per test."""
    application = create_app("testing")
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    """Return a Flask test client backed by an isolated in-memory database."""
    return app.test_client()


def _register_user(client, username="learner_one", email="learner@example.com", password="Password123!"):
    return client.post(
        "/api/register",
        json={"username": username, "email": email, "password": password},
    )


def test_health_endpoint(client):
    """GET /api/health returns the exact expected status payload."""
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.get_json() == {
        "status": "success",
        "message": "SkillForge AI backend is running",
    }


def test_register_success_and_hashes_password(app, client):
    """Valid registration persists the user with a hashed password and opens a session."""
    response = _register_user(client)
    assert response.status_code == 201

    payload = response.get_json()
    assert payload["status"] == "success"
    assert payload["user"]["username"] == "learner_one"
    assert payload["user"]["email"] == "learner@example.com"
    assert "password_hash" not in payload["user"]

    with app.app_context():
        user = db.session.scalar(db.select(User).where(User.email == "learner@example.com"))
        assert user is not None
        assert user.password_hash != "Password123!"
        assert user.check_password("Password123!") is True


def test_register_duplicate_email_rejected(client):
    """Registering a second account with the same email (case-insensitive) returns 409."""
    first = _register_user(client, username="first_user", email="dup@example.com")
    assert first.status_code == 201

    second = _register_user(client, username="second_user", email="DUP@example.com")
    assert second.status_code == 409
    assert second.get_json()["status"] == "error"
    assert "email" in second.get_json().get("errors", {})


def test_register_duplicate_username_rejected(client):
    """Registering a second account with the same username returns 409."""
    first = _register_user(client, username="SameName", email="one@example.com")
    assert first.status_code == 201

    second = _register_user(client, username="samename", email="two@example.com")
    assert second.status_code == 409
    assert "username" in second.get_json().get("errors", {})


@pytest.mark.parametrize(
    "payload, expected_error_fields",
    [
        ({}, {"username", "email", "password"}),
        ({"username": "ab", "email": "bad-email", "password": "123"}, {"username", "email", "password"}),
        ({"username": "valid_user", "email": "valid@example.com", "password": "short"}, {"password"}),
        ({"username": "bad name!", "email": "valid@example.com", "password": "Password123!"}, {"username"}),
    ],
)
def test_register_invalid_data_rejected(client, payload, expected_error_fields):
    """Invalid registration payloads return HTTP 400 with field-level messages."""
    response = client.post("/api/register", json=payload)
    assert response.status_code == 400
    body = response.get_json()
    assert body["status"] == "error"
    assert expected_error_fields.issubset(set(body["errors"].keys()))


def test_register_requires_json_content_type(client):
    """Non-JSON requests to registration return HTTP 400."""
    response = client.post("/api/register", data="username=abc")
    assert response.status_code == 400
    assert response.get_json()["status"] == "error"


def test_login_with_correct_credentials(client):
    """Login succeeds with valid email (case-insensitive) and password."""
    _register_user(client, email="login@example.com", password="SecurePassword99")
    client.post("/api/logout")

    response = client.post(
        "/api/login",
        json={"email": "LOGIN@example.com", "password": "SecurePassword99"},
    )
    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == "success"
    assert body["user"]["email"] == "login@example.com"
    assert "password_hash" not in body["user"]


def test_login_with_incorrect_credentials(client):
    """Login fails with HTTP 401 for wrong password or unknown email."""
    _register_user(client, email="member@example.com", password="CorrectPassword1!")
    client.post("/api/logout")

    wrong_password = client.post(
        "/api/login",
        json={"email": "member@example.com", "password": "WrongPassword1!"},
    )
    assert wrong_password.status_code == 401
    assert wrong_password.get_json()["status"] == "error"

    unknown_email = client.post(
        "/api/login",
        json={"email": "ghost@example.com", "password": "CorrectPassword1!"},
    )
    assert unknown_email.status_code == 401
    assert unknown_email.get_json()["message"] == wrong_password.get_json()["message"]


def test_login_missing_fields_returns_400(client):
    """Login rejects missing email or password with HTTP 400."""
    response = client.post("/api/login", json={"email": "member@example.com"})
    assert response.status_code == 400
    assert response.get_json()["status"] == "error"


def test_dashboard_requires_authentication(client):
    """Protected API endpoints return HTTP 401 when unauthenticated."""
    dash_response = client.get("/api/dashboard")
    assert dash_response.status_code == 401
    assert dash_response.get_json()["status"] == "error"

    me_response = client.get("/api/me")
    assert me_response.status_code == 401


def test_dashboard_returns_structured_placeholder_data_when_authenticated(client):
    """GET /api/dashboard returns expected structured sections for signed-in users."""
    _register_user(client, username="dash_user", email="dash@example.com")

    response = client.get("/api/dashboard")
    assert response.status_code == 200

    body = response.get_json()
    assert body["status"] == "success"
    assert body["is_placeholder_data"] is True
    assert body["user"]["username"] == "dash_user"
    assert "summary" in body
    assert "learning_progress" in body
    assert "active_learning_paths" in body
    assert "recent_assessments" in body
    assert "recommended_next_steps" in body
    assert len(body["active_learning_paths"]) >= 1
    assert len(body["recent_assessments"]) >= 1


def test_logout_clears_session_and_revokes_access(client):
    """POST /api/logout removes session access to protected endpoints."""
    _register_user(client)
    assert client.get("/api/dashboard").status_code == 200

    logout_response = client.post("/api/logout")
    assert logout_response.status_code == 200
    assert client.get("/api/dashboard").status_code == 401


def test_html_pages_and_dashboard_redirect(client):
    """Public pages render cleanly and /dashboard redirects unauthenticated visitors."""
    assert client.get("/").status_code == 200
    assert client.get("/login").status_code == 200
    assert client.get("/register").status_code == 200

    unauth_dash = client.get("/dashboard", follow_redirects=False)
    assert unauth_dash.status_code == 302
    assert "/login" in unauth_dash.headers["Location"]

    _register_user(client)
    auth_dash = client.get("/dashboard")
    assert auth_dash.status_code == 200
    assert b"Welcome back" in auth_dash.data

    # Authenticated visitors are redirected away from login/register pages.
    assert client.get("/login", follow_redirects=False).status_code == 302
    assert client.get("/register", follow_redirects=False).status_code == 302
