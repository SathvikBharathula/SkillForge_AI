"""Phase 6 Stage C — Production Configuration, ProxyFix, Health & Render Artifact Tests."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest
from werkzeug.middleware.proxy_fix import ProxyFix

from backend import create_app
from backend.extensions import db
from config import (
    ProductionConfig,
    normalize_database_url,
    resolve_flask_debug,
    resolve_upload_dir,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


def test_flask_debug_override_and_production_forced_off(monkeypatch):
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("FLASK_DEBUG", "true")
    assert resolve_flask_debug() is False
    assert resolve_flask_debug("production") is False

    monkeypatch.setenv("FLASK_ENV", "development")
    monkeypatch.setenv("FLASK_DEBUG", "false")
    assert resolve_flask_debug() is False

    monkeypatch.setenv("FLASK_DEBUG", "true")
    assert resolve_flask_debug() is True

    monkeypatch.delenv("FLASK_DEBUG", raising=False)
    assert resolve_flask_debug("development") is True
    assert resolve_flask_debug("testing") is False


def test_postgres_url_normalization_and_default_sqlite(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    default_uri = normalize_database_url(None)
    assert default_uri.startswith("sqlite:///")
    assert default_uri.endswith("database/skillforge.db")

    pg_uri = normalize_database_url("postgres://user:pass@host:5432/skillforge")
    assert pg_uri == "postgresql://user:pass@host:5432/skillforge"

    render_sqlite = normalize_database_url("sqlite:////var/data/skillforge.db")
    assert render_sqlite == "sqlite:////var/data/skillforge.db"


def test_custom_sqlite_parent_and_upload_dir_created_safely(monkeypatch, tmp_path):
    custom_db_path = tmp_path / "persistent" / "nested" / "skillforge.db"
    custom_upload_dir = tmp_path / "persistent" / "uploads"
    assert not custom_db_path.parent.exists()
    assert not custom_upload_dir.exists()

    monkeypatch.setenv("SECRET_KEY", "a-strong-production-secret-token-for-pytest-1234")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{custom_db_path.resolve().as_posix()}")
    monkeypatch.setenv("UPLOAD_DIR", str(custom_upload_dir))

    app = create_app("production")
    try:
        assert app.config["DEBUG"] is False
        assert app.config["SESSION_COOKIE_SECURE"] is True
        assert app.config["UPLOAD_FOLDER"] == str(custom_upload_dir)
        assert custom_db_path.parent.is_dir()
        assert custom_db_path.exists()
        assert custom_upload_dir.is_dir()
        assert isinstance(app.wsgi_app, ProxyFix)
        assert app.wsgi_app.x_for == 1
        assert app.wsgi_app.x_proto == 1
        assert app.wsgi_app.x_host == 1
    finally:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()

    # Re-initializing must NOT wipe or reset an existing SQLite database.
    app2 = create_app("production")
    try:
        assert custom_db_path.exists()
        assert resolve_upload_dir() == str(custom_upload_dir)
    finally:
        with app2.app_context():
            db.session.remove()
            db.engine.dispose()


def test_proxyfix_detects_https_behind_render_proxy(monkeypatch, tmp_path):
    custom_db_path = tmp_path / "proxy_test.db"
    monkeypatch.setenv("SECRET_KEY", "a-strong-production-secret-token-for-pytest-1234")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{custom_db_path.resolve().as_posix()}")
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "proxy_uploads"))

    app = create_app("production")
    try:
        client = app.test_client()
        resp = client.get(
            "/api/health",
            headers={
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "skillforge.onrender.com",
            },
        )
        assert resp.status_code == 200
        # Login sets Secure cookie when SESSION_COOKIE_SECURE=True
        reg = client.post(
            "/api/register",
            json={"username": "proxy_user", "email": "proxy@example.com", "password": "Password123!"},
            headers={
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "skillforge.onrender.com",
            },
        )
        assert reg.status_code == 201
        set_cookie = reg.headers.get("Set-Cookie", "")
        assert "Secure" in set_cookie
        assert "HttpOnly" in set_cookie
    finally:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()


def test_health_endpoint_checks_database_and_hides_internals(monkeypatch):
    app = create_app("testing")
    try:
        client = app.test_client()
        ok = client.get("/api/health")
        assert ok.status_code == 200
        assert ok.get_json() == {
            "status": "success",
            "message": "SkillForge AI backend is running",
        }

        def _db_down(*_args, **_kwargs):
            raise RuntimeError("sqlite:///secret/path/skillforge.db password=oops")

        with app.app_context():
            monkeypatch.setattr(db.session, "execute", _db_down)
            fail = client.get("/api/health")
        assert fail.status_code == 503
        body = fail.get_json()
        assert body["status"] == "error"
        assert "sqlite" not in fail.get_data(as_text=True).lower()
        assert "secret/path" not in fail.get_data(as_text=True).lower()
        assert "password" not in fail.get_data(as_text=True).lower()
    finally:
        with app.app_context():
            db.session.remove()
            db.drop_all()


def test_production_config_rejects_missing_default_and_short_secrets(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(ValueError, match="SECRET_KEY"):
        ProductionConfig.validate()

    monkeypatch.setenv("SECRET_KEY", "skillforge-dev-only-secret-change-in-prod")
    with pytest.raises(ValueError, match="SECRET_KEY"):
        ProductionConfig.validate()

    monkeypatch.setenv("SECRET_KEY", "too-short")
    with pytest.raises(ValueError, match="24 characters"):
        ProductionConfig.validate()

    monkeypatch.setenv("SECRET_KEY", "strong-production-secret-token-with-enough-length")
    ProductionConfig.validate()


def test_wsgi_entrypoint_imports_production_app(monkeypatch, tmp_path):
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "a-strong-production-secret-token-for-wsgi-12345")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'wsgi.db').resolve().as_posix()}")
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "wsgi_uploads"))

    sys.modules.pop("wsgi", None)
    wsgi_mod = importlib.import_module("wsgi")
    try:
        assert wsgi_mod.app is not None
        assert wsgi_mod.app.config["DEBUG"] is False
        assert wsgi_mod.app.config["SESSION_COOKIE_SECURE"] is True
        assert isinstance(wsgi_mod.app.wsgi_app, ProxyFix)
    finally:
        with wsgi_mod.app.app_context():
            db.session.remove()
            db.engine.dispose()
        sys.modules.pop("wsgi", None)


def test_gunicorn_config_and_render_yaml_structure(monkeypatch):
    monkeypatch.setenv("PORT", "10000")
    sys.modules.pop("gunicorn.conf", None)
    ns: dict[str, object] = {}
    exec((ROOT_DIR / "gunicorn.conf.py").read_text(encoding="utf-8"), ns)
    assert ns["bind"] == "0.0.0.0:10000"
    assert ns["worker_class"] == "gthread"
    assert ns["workers"] == 1
    assert ns["threads"] == 4
    assert ns["accesslog"] == "-"
    assert ns["errorlog"] == "-"
    assert ns["preload_app"] is False

    render_text = (ROOT_DIR / "render.yaml").read_text(encoding="utf-8")
    assert "plan: starter" in render_text
    assert "mountPath: /var/data" in render_text
    assert "sqlite:////var/data/skillforge.db" in render_text
    assert "UPLOAD_DIR" in render_text
    assert "/var/data/uploads" in render_text
    assert "healthCheckPath: /api/health" in render_text
    assert "gunicorn -c gunicorn.conf.py wsgi:app" in render_text
    assert "sync: false" in render_text
    assert "sk_" not in render_text

    req_text = (ROOT_DIR / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "gunicorn" in req_text
