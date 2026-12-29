"""Health-check endpoint blueprint."""

from __future__ import annotations

from flask import Blueprint, jsonify
from flask.typing import ResponseReturnValue

health_bp = Blueprint("health", __name__, url_prefix="/api")


@health_bp.get("/health")
def health_check() -> ResponseReturnValue:
    """Return service liveness status."""
    return (
        jsonify(
            {
                "status": "success",
                "message": "SkillForge AI backend is running",
            }
        ),
        200,
    )
