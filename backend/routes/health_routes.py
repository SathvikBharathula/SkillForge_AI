"""Health-check endpoint blueprint with lightweight database connectivity verification."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify
from flask.typing import ResponseReturnValue
from sqlalchemy import text

from backend.extensions import db

health_bp = Blueprint("health", __name__, url_prefix="/api")


@health_bp.get("/health")
def health_check() -> ResponseReturnValue:
    """Verify application liveness and database connectivity without leaking internals."""
    try:
        db.session.execute(text("SELECT 1"))
    except Exception as exc:
        db.session.rollback()
        current_app.logger.warning("Health check database failure (%s)", type(exc).__name__)
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Database connectivity check failed.",
                }
            ),
            503,
        )

    return (
        jsonify(
            {
                "status": "success",
                "message": "SkillForge AI backend is running",
            }
        ),
        200,
    )
