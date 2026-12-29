"""Flask application factory for SkillForge AI."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, jsonify, render_template, request
from flask.typing import ResponseReturnValue
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.engine.url import make_url
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from backend.extensions import db
from backend.routes import register_blueprints
from config import (
    BASE_DIR,
    CONFIG_MAP,
    normalize_database_url,
    resolve_upload_dir,
)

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


def _ensure_sqlite_parent_dir(database_uri: str) -> None:
    """Create parent directory for file-based SQLite databases without overwriting files."""
    if not database_uri:
        return
    try:
        parsed = make_url(database_uri)
    except Exception:
        return
    if not parsed.drivername.startswith("sqlite"):
        return
    db_file = parsed.database
    if not db_file or db_file == ":memory:" or db_file.startswith("file:"):
        return
    db_path = Path(db_file)
    if not db_path.is_absolute():
        db_path = (BASE_DIR / db_path).resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)


def _ensure_directories(app: Flask) -> None:
    """Ensure configured SQLite parent and upload directories exist before startup."""
    _ensure_sqlite_parent_dir(str(app.config.get("SQLALCHEMY_DATABASE_URI", "")))
    Path(app.config["UPLOAD_FOLDER"]).expanduser().resolve().mkdir(parents=True, exist_ok=True)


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


def _register_csrf_origin_guard(app: Flask) -> None:
    """Enforce same-origin Origin/Referer checks on state-changing /api/* requests.

    Works alongside SameSite=Lax + HttpOnly session cookies to defend against
    cross-site request forgery on both JSON and multipart upload endpoints.
    Requests without Origin or Referer (e.g., direct CLI or automated tests)
    are allowed through; explicit cross-origin requests are rejected with 403.
    """
    unsafe_methods = frozenset({"POST", "PUT", "PATCH", "DELETE"})

    @app.before_request
    def _check_same_origin():
        if request.method not in unsafe_methods or not request.path.startswith("/api/"):
            return None

        source = request.headers.get("Origin") or request.headers.get("Referer")
        if not source:
            return None

        parsed_source = urlsplit(source)
        parsed_host = urlsplit(request.host_url)
        if (
            parsed_source.scheme.lower() != parsed_host.scheme.lower()
            or parsed_source.netloc.lower() != parsed_host.netloc.lower()
        ):
            return (
                jsonify(
                    {
                        "status": "error",
                        "code": "csrf_origin_mismatch",
                        "message": "Cross-origin request blocked.",
                    }
                ),
                403,
            )
        return None


def _register_security_headers(app: Flask) -> None:
    """Apply baseline HTTP security headers to all responses."""

    @app.after_request
    def _apply_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "microphone=(self), camera=(), geolocation=()",
        )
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

    # Read dynamic deployment overrides at app-creation time so env changes are respected.
    if resolved_env != "testing":
        app.config["SQLALCHEMY_DATABASE_URI"] = normalize_database_url(
            os.environ.get("DATABASE_URL")
        )
        app.config["UPLOAD_FOLDER"] = resolve_upload_dir(os.environ.get("UPLOAD_DIR"))
    if resolved_env == "production":
        app.config["SECRET_KEY"] = os.environ["SECRET_KEY"].strip()
        app.config["DEBUG"] = False
        proxy_hops = max(0, int(app.config.get("TRUSTED_PROXY_COUNT", 1)))
        if proxy_hops > 0:
            app.wsgi_app = ProxyFix(  # type: ignore[method-assign]
                app.wsgi_app,
                x_for=proxy_hops,
                x_proto=proxy_hops,
                x_host=proxy_hops,
                x_prefix=0,
            )

    _ensure_directories(app)
    db.init_app(app)

    # Import models so SQLAlchemy registers metadata before creating tables.
    from backend import models  # noqa: F401

    with app.app_context():
        _ensure_sqlite_foreign_keys()
        db.create_all()

    register_blueprints(app)
    _register_csrf_origin_guard(app)
    _register_error_handlers(app)
    _register_security_headers(app)

    return app
