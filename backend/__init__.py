"""Flask application factory for SkillForge AI."""

from __future__ import annotations

import os
from pathlib import Path

from flask import Flask, jsonify, render_template, request
from flask.typing import ResponseReturnValue
from sqlalchemy import event
from sqlalchemy.engine import Engine
from werkzeug.exceptions import HTTPException

from backend.extensions import db
from backend.routes import register_blueprints
from config import BASE_DIR, CONFIG_MAP, DATABASE_DIR

FRONTEND_DIR = BASE_DIR / "frontend"
_SQLITE_PRAGMA_REGISTERED = False


def _ensure_sqlite_foreign_keys() -> None:
    """Register the SQLite PRAGMA foreign_keys=ON listener exactly once."""
    global _SQLITE_PRAGMA_REGISTERED
    if _SQLITE_PRAGMA_REGISTERED:
        return

    @event.listens_for(Engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        if "sqlite" in type(dbapi_connection).__module__:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    _SQLITE_PRAGMA_REGISTERED = True


def _ensure_directories(app: Flask) -> None:
    """Ensure required local storage directories exist before startup."""
    DATABASE_DIR.mkdir(parents=True, exist_ok=True)
    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)


def _register_error_handlers(app: Flask) -> None:
    """Register safe JSON error handlers for API routes and clean page fallbacks."""

    def _handle_http_error(error: HTTPException) -> ResponseReturnValue:
        status_code = error.code or 500
        safe_messages = {
            400: "The request could not be processed.",
            401: "Authentication required.",
            403: "You do not have permission to access this resource.",
            404: "The requested resource was not found.",
            405: "This HTTP method is not allowed for the requested URL.",
            413: "The uploaded payload exceeds the maximum allowed size.",
            500: "An unexpected server error occurred.",
        }
        message = safe_messages.get(status_code, error.description or "Request error.")

        if request.path.startswith("/api/"):
            return jsonify({"status": "error", "message": message}), status_code

        return (
            render_template(
                "index.html",
                error_banner=f"{status_code}: {message}",
                current_user=None,
            ),
            status_code,
        )

    for code in (400, 401, 403, 404, 405, 413):
        app.register_error_handler(code, _handle_http_error)

    @app.errorhandler(Exception)
    def _handle_unexpected_error(error: Exception) -> ResponseReturnValue:
        if isinstance(error, HTTPException):
            return _handle_http_error(error)

        app.logger.exception("Unhandled application error: %s", error)
        if request.path.startswith("/api/"):
            return (
                jsonify(
                    {
                        "status": "error",
                        "message": "An unexpected server error occurred.",
                    }
                ),
                500,
            )
        return (
            render_template(
                "index.html",
                error_banner="500: An unexpected error occurred. Please try again.",
                current_user=None,
            ),
            500,
        )


def _register_security_headers(app: Flask) -> None:
    """Apply baseline HTTP security headers to all responses."""

    @app.after_request
    def _apply_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response


def create_app(config_name: str | None = None) -> Flask:
    """Create and configure a SkillForge AI Flask application instance."""
    resolved_env = (config_name or os.environ.get("FLASK_ENV") or "development").lower()
    config_cls = CONFIG_MAP.get(resolved_env, CONFIG_MAP["default"])
    config_cls.validate()

    app = Flask(
        __name__,
        template_folder=str(FRONTEND_DIR / "templates"),
        static_folder=str(FRONTEND_DIR / "static"),
        static_url_path="/static",
    )
    app.config.from_object(config_cls)

    _ensure_directories(app)
    db.init_app(app)

    # Import models so SQLAlchemy registers metadata before creating tables.
    from backend import models  # noqa: F401

    with app.app_context():
        _ensure_sqlite_foreign_keys()
        db.create_all()

    register_blueprints(app)
    _register_error_handlers(app)
    _register_security_headers(app)

    return app
