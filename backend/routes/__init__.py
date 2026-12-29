"""Route blueprint registration for SkillForge AI."""

from __future__ import annotations

from flask import Blueprint, Flask, redirect, render_template, url_for
from flask.typing import ResponseReturnValue

from backend.routes.ai_routes import ai_bp
from backend.routes.auth_routes import auth_bp, get_authenticated_user
from backend.routes.dashboard_routes import dashboard_bp
from backend.routes.health_routes import health_bp
from backend.routes.learning_routes import learning_bp

pages_bp = Blueprint("pages", __name__)


@pages_bp.get("/")
def landing_page() -> ResponseReturnValue:
    """Render the public SkillForge AI landing page."""
    return render_template("index.html", current_user=get_authenticated_user())


@pages_bp.get("/login")
def login_page() -> ResponseReturnValue:
    """Render the login screen, or redirect signed-in users to the dashboard."""
    if get_authenticated_user() is not None:
        return redirect(url_for("pages.dashboard_page"))
    return render_template("login.html")


@pages_bp.get("/register")
def register_page() -> ResponseReturnValue:
    """Render the registration screen, or redirect signed-in users to the dashboard."""
    if get_authenticated_user() is not None:
        return redirect(url_for("pages.dashboard_page"))
    return render_template("register.html")


@pages_bp.get("/dashboard")
def dashboard_page() -> ResponseReturnValue:
    """Render the authenticated learner dashboard."""
    user = get_authenticated_user()
    if user is None:
        return redirect(url_for("pages.login_page"))
    return render_template("dashboard.html", current_user=user)


def register_blueprints(app: Flask) -> None:
    """Attach all API and page blueprints to the Flask application."""
    app.register_blueprint(health_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(ai_bp)
    app.register_blueprint(learning_bp)
    app.register_blueprint(pages_bp)
