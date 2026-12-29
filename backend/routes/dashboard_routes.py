"""Dashboard API blueprint returning structured placeholder metrics."""

from __future__ import annotations

from flask import Blueprint, jsonify
from flask.typing import ResponseReturnValue

from backend.routes.auth_routes import get_authenticated_user, login_required_api

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/api")


@dashboard_bp.get("/dashboard")
@login_required_api
def get_dashboard() -> ResponseReturnValue:
    """Return structured placeholder dashboard data for the signed-in user.

    Note: All learning statistics below are static Phase 1 preview values.
    Live persistence and AI-powered metrics will be introduced in later phases.
    """
    user = get_authenticated_user()
    assert user is not None

    return (
        jsonify(
            {
                "status": "success",
                "is_placeholder_data": True,
                "user": user.to_dict(),
                "summary": {
                    "active_paths": 3,
                    "completed_modules": 12,
                    "total_modules": 24,
                    "practice_streak_days": 5,
                    "readiness_score": 74,
                },
                "learning_progress": {
                    "overall_completion": 50,
                    "weekly_target_hours": 8,
                    "completed_hours": 5.5,
                    "breakdown": [
                        {"label": "Core Concepts", "percent": 78},
                        {"label": "Technical Practice", "percent": 52},
                        {"label": "Voice Mock Interviews", "percent": 20},
                    ],
                },
                "active_learning_paths": [
                    {
                        "id": "path-python-backend",
                        "title": "Python & Backend Architecture",
                        "category": "Backend",
                        "language": "English",
                        "completed_modules": 6,
                        "total_modules": 10,
                        "progress_percent": 60,
                        "status": "In Progress",
                    },
                    {
                        "id": "path-dsa-foundations",
                        "title": "Data Structures & Problem Solving",
                        "category": "Algorithms",
                        "language": "English",
                        "completed_modules": 4,
                        "total_modules": 8,
                        "progress_percent": 50,
                        "status": "In Progress",
                    },
                    {
                        "id": "path-system-design",
                        "title": "System Design Interview Prep",
                        "category": "Architecture",
                        "language": "Multilingual",
                        "completed_modules": 2,
                        "total_modules": 6,
                        "progress_percent": 33,
                        "status": "Started",
                    },
                ],
                "recent_assessments": [
                    {
                        "id": "asmt-101",
                        "title": "REST API Design Fundamentals",
                        "mode": "Text",
                        "score": 84,
                        "date": "Preview",
                        "status": "Completed",
                    },
                    {
                        "id": "asmt-102",
                        "title": "SQL Indexing & Query Planning",
                        "mode": "Text",
                        "score": 71,
                        "date": "Preview",
                        "status": "Reviewed",
                    },
                    {
                        "id": "asmt-103",
                        "title": "Behavioral & Architecture Walkthrough",
                        "mode": "Voice",
                        "score": None,
                        "date": "Upcoming",
                        "status": "Scheduled",
                    },
                ],
                "recommended_next_steps": [
                    {
                        "id": "step-upload",
                        "title": "Prepare Your Study PDFs",
                        "description": "Collect lecture notes, syllabi, or documentation to turn into personalized roadmaps in Phase 2.",
                        "tag": "Phase 2",
                    },
                    {
                        "id": "step-language",
                        "title": "Choose Preferred Learning Language",
                        "description": "Multilingual explanations and practice sessions powered by Sarvam AI will unlock in upcoming phases.",
                        "tag": "Upcoming",
                    },
                    {
                        "id": "step-voice",
                        "title": "Get Ready for Voice Practice",
                        "description": "Ensure your microphone is ready so you can practice speaking through technical answers naturally.",
                        "tag": "Voice Lab",
                    },
                ],
            }
        ),
        200,
    )
