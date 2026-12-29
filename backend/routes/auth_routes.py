"""Authentication blueprint using secure Flask sessions and password hashing."""

from __future__ import annotations

import re
from collections.abc import Callable
from functools import wraps
from typing import Any

from flask import Blueprint, jsonify, request, session
from flask.typing import ResponseReturnValue
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from backend.extensions import db
from backend.models.user import User

auth_bp = Blueprint("auth", __name__, url_prefix="/api")

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,29}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def get_authenticated_user() -> User | None:
    """Return the currently logged-in User, clearing stale session IDs if absent."""
    user_id = session.get("user_id")
    if not isinstance(user_id, int):
        return None
    user = db.session.get(User, user_id)
    if user is None:
        session.clear()
        return None
    return user


def login_required_api(view_func: Callable[..., ResponseReturnValue]) -> Callable[..., ResponseReturnValue]:
    """Protect API endpoints by requiring a valid authenticated session."""

    @wraps(view_func)
    def wrapped(*args: Any, **kwargs: Any) -> ResponseReturnValue:
        user = get_authenticated_user()
        if user is None:
            return (
                jsonify(
                    {
                        "status": "error",
                        "message": "Authentication required. Please log in.",
                    }
                ),
                401,
            )
        return view_func(*args, **kwargs)

    return wrapped


def _extract_json_object() -> tuple[dict[str, Any] | None, tuple[ResponseReturnValue, int] | None]:
    """Parse and validate that the request body is a JSON object."""
    if not request.is_json:
        return None, (
            jsonify(
                {
                    "status": "error",
                    "message": "Request body must be valid JSON.",
                }
            ),
            400,
        )
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return None, (
            jsonify(
                {
                    "status": "error",
                    "message": "Invalid JSON payload.",
                }
            ),
            400,
        )
    return payload, None


def _validate_registration(payload: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    """Validate registration fields and return (cleaned_data, errors)."""
    errors: dict[str, str] = {}

    raw_username = payload.get("username")
    raw_email = payload.get("email")
    raw_password = payload.get("password")

    username = raw_username.strip() if isinstance(raw_username, str) else ""
    email = raw_email.strip().lower() if isinstance(raw_email, str) else ""
    password = raw_password if isinstance(raw_password, str) else ""

    if not username:
        errors["username"] = "Username is required."
    elif not USERNAME_PATTERN.match(username):
        errors["username"] = (
            "Username must be 3-30 characters and use letters, numbers, underscores, or hyphens."
        )

    if not email:
        errors["email"] = "Email address is required."
    elif len(email) > 120 or not EMAIL_PATTERN.match(email):
        errors["email"] = "Please provide a valid email address."

    if not password:
        errors["password"] = "Password is required."
    elif len(password) < MIN_PASSWORD_LENGTH:
        errors["password"] = f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    elif len(password) > MAX_PASSWORD_LENGTH:
        errors["password"] = f"Password must be at most {MAX_PASSWORD_LENGTH} characters long."

    cleaned = {"username": username, "email": email, "password": password}
    return cleaned, errors


@auth_bp.post("/register")
def register() -> ResponseReturnValue:
    """Register a new user account with a securely hashed password."""
    payload, error_response = _extract_json_object()
    if error_response is not None:
        return error_response
    assert payload is not None

    cleaned, errors = _validate_registration(payload)
    if errors:
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Please fix the validation errors and try again.",
                    "errors": errors,
                }
            ),
            400,
        )

    existing_email = db.session.scalar(
        db.select(User).where(func.lower(User.email) == cleaned["email"])
    )
    if existing_email is not None:
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "An account with this email address already exists.",
                    "errors": {"email": "Email address is already registered."},
                }
            ),
            409,
        )

    existing_username = db.session.scalar(
        db.select(User).where(func.lower(User.username) == cleaned["username"].lower())
    )
    if existing_username is not None:
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "This username is already taken.",
                    "errors": {"username": "Username is already in use."},
                }
            ),
            409,
        )

    user = User(username=cleaned["username"], email=cleaned["email"])
    user.set_password(cleaned["password"])

    try:
        db.session.add(user)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "An account with that email or username already exists.",
                }
            ),
            409,
        )

    session.clear()
    session.permanent = True
    session["user_id"] = user.id

    return (
        jsonify(
            {
                "status": "success",
                "message": "Account created successfully.",
                "user": user.to_dict(),
            }
        ),
        201,
    )


@auth_bp.post("/login")
def login() -> ResponseReturnValue:
    """Authenticate an existing user and create a session."""
    payload, error_response = _extract_json_object()
    if error_response is not None:
        return error_response
    assert payload is not None

    raw_email = payload.get("email")
    raw_password = payload.get("password")

    email = raw_email.strip().lower() if isinstance(raw_email, str) else ""
    password = raw_password if isinstance(raw_password, str) else ""

    if not email or not password:
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Both email and password are required.",
                }
            ),
            400,
        )

    user = db.session.scalar(db.select(User).where(func.lower(User.email) == email))
    if user is None or not user.check_password(password):
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Invalid email or password.",
                }
            ),
            401,
        )

    session.clear()
    session.permanent = True
    session["user_id"] = user.id

    return (
        jsonify(
            {
                "status": "success",
                "message": "Logged in successfully.",
                "user": user.to_dict(),
            }
        ),
        200,
    )


@auth_bp.post("/logout")
def logout() -> ResponseReturnValue:
    """Clear the current user session."""
    session.clear()
    return (
        jsonify(
            {
                "status": "success",
                "message": "Logged out successfully.",
            }
        ),
        200,
    )


@auth_bp.get("/me")
@login_required_api
def current_user() -> ResponseReturnValue:
    """Return the authenticated user's safe profile details."""
    user = get_authenticated_user()
    assert user is not None
    return (
        jsonify(
            {
                "status": "success",
                "user": user.to_dict(),
            }
        ),
        200,
    )
