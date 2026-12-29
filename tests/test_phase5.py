"""Phase 5 tests for unified workspace, real analytics payloads, and UI safety contracts."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from backend import create_app
from backend.extensions import db
from backend.models.learning import LearningMaterial


def _fake_chat_response(content: str) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=content))]
    )


def _build_pdf_bytes(text: str) -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font_dict = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_dict})}
    )
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 50 720 Td ({text}) Tj ET".encode("latin-1", "replace"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


@pytest.fixture()
def app(tmp_path):
    application = create_app("testing")
    application.config["UPLOAD_FOLDER"] = str(tmp_path / "uploads")
    application.config["SARVAM_API_KEY"] = "sk_fake_phase5_key"
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def _register(client, username="phase5_user", email="p5@example.com"):
    resp = client.post(
        "/api/register",
        json={"username": username, "email": email, "password": "Password123!"},
    )
    assert resp.status_code == 201


def test_empty_user_progress_has_zero_fake_analytics(client):
    _register(client)
    resp = client.get("/api/progress")
    assert resp.status_code == 200
    p = resp.get_json()["progress"]
    assert p["total_documents"] == 0
    assert p["total_modules"] == 0
    assert p["total_topics"] == 0
    assert p["completed_topics"] == 0
    assert p["pending_topics"] == 0
    assert p["average_score"] == 0.0
    assert p["module_progress"] == []
    assert p["score_history"] == []
    assert p["strong_areas"] == []
    assert p["weak_areas"] == []
    assert p["continue_topic"] is None
    assert p["recommended_next_action"]["type"] == "upload"
    assert p["activity_history"] == []


def test_analytics_payload_computes_real_module_progress_scores_and_areas(app, client, monkeypatch):
    _register(client)
    pdf = _build_pdf_bytes(
        "Ensemble learning combines bagging and boosting. Reinforcement learning uses Markov Decision Processes."
    )
    up = client.post(
        "/api/materials/upload",
        data={"file": (io.BytesIO(pdf), "ml.pdf", "application/pdf"), "title": "ML Notes"},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    mat_id = up.get_json()["material"]["id"]

    with app.app_context():
        mat = db.session.get(LearningMaterial, mat_id)
        mat.subject = "Machine Learning"
        mat.processing_status = "completed"
        mat.structure_json = json.dumps(
            {
                "title": "ML Notes",
                "subject": "Machine Learning",
                "chapters": [
                    {
                        "title": "Unit IV: Ensemble Learning",
                        "summary": "Bagging & boosting",
                        "topics": [
                            {"title": "Bagging", "difficulty": "medium"},
                            {"title": "Boosting", "difficulty": "hard"},
                        ],
                    }
                ],
                "important_concepts": ["variance"],
                "prerequisites": [],
                "suggested_learning_sequence": ["Bagging", "Boosting"],
                "uncertain_or_inferred": [],
            }
        )
        db.session.commit()

    mock_client = MagicMock()
    mock_client.chat.completions_v2.return_value = _fake_chat_response(json.dumps({"modules": []}))
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    rm = client.post(
        f"/api/materials/{mat_id}/roadmap",
        json={"learning_goal": "Pass exams", "available_time": "2 days", "current_knowledge": "Intermediate"},
    )
    assert rm.status_code == 201
    topics = rm.get_json()["roadmap"]["modules"][0]["topics"]
    bagging_id, boosting_id = topics[0]["id"], topics[1]["id"]

    # Evaluate Bagging high (86 -> strong) & Boosting low (50 -> weak)
    mock_client.chat.completions_v2.side_effect = [
        _fake_chat_response(json.dumps({
            "correctness_score": 90, "concept_coverage_score": 80,
            "concept_coverage": "Covered parallel training.", "missing_concepts": [],
            "technical_accuracy_score": 85, "technical_accuracy": "Accurate.",
            "clarity_score": 90, "clarity": "Clear.",
            "improvement_suggestions": ["Add OOB note."], "overall_score": 86,
        })),
        _fake_chat_response("Strong grasp of bagging!"),
        _fake_chat_response(json.dumps({
            "correctness_score": 50, "concept_coverage_score": 50,
            "concept_coverage": "Partial mention of sequential training.", "missing_concepts": ["residuals"],
            "technical_accuracy_score": 50, "technical_accuracy": "Needs depth.",
            "clarity_score": 50, "clarity": "Brief.",
            "improvement_suggestions": ["Review gradient residuals."], "overall_score": 50,
        })),
        _fake_chat_response("Review how boosting fits residuals sequentially."),
    ]
    assert client.post(
        f"/api/learning/topics/{bagging_id}/evaluate",
        json={"question": "Explain bagging.", "expected_concepts": ["variance"], "student_answer": "Parallel bootstrap models reduce variance."},
    ).status_code == 201
    assert client.post(
        f"/api/learning/topics/{boosting_id}/evaluate",
        json={"question": "Explain boosting.", "expected_concepts": ["residuals"], "student_answer": "Boosting uses weak learners."},
    ).status_code == 201
    assert client.post(f"/api/learning/topics/{bagging_id}/complete").status_code == 200

    prog = client.get("/api/progress").get_json()["progress"]
    assert prog["completed_topics"] == 1
    assert prog["pending_topics"] == 1
    assert prog["overall_completion_percent"] == 50
    assert prog["average_score"] == 68.0
    assert len(prog["module_progress"]) == 1
    assert prog["module_progress"][0]["completion_percent"] == 50
    assert [s["overall_score"] for s in prog["score_history"]] == [86, 50]
    assert prog["strong_areas"][0]["title"] == "Bagging"
    assert prog["weak_areas"][0]["title"] == "Boosting"
    assert prog["continue_topic"]["id"] == boosting_id
    assert prog["recommended_next_action"]["type"] == "study"
    assert len(prog["activity_history"]) >= 4


def test_unified_dashboard_template_and_js_safety_contract():
    root = Path(__file__).resolve().parent.parent
    dashboard_html = (root / "frontend" / "templates" / "dashboard.html").read_text(encoding="utf-8")
    css = (root / "frontend" / "static" / "css" / "style.css").read_text(encoding="utf-8")

    # All 5 unified views present; placeholder preview removed
    for view in ('data-view="overview"', 'data-view="materials"', 'data-view="study"', 'data-view="voice-studio"', 'data-view="analytics"'):
        assert view in dashboard_html
    assert "Phase 1 Preview Data" not in dashboard_html
    assert "moduleProgressChart" in dashboard_html
    assert "scoreHistoryChart" in dashboard_html
    assert "studyPrevBtn" in dashboard_html
    assert "studyNextBtn" in dashboard_html
    assert "ovSpotlight" in dashboard_html

    # Light editorial design system tokens verified
    assert "#f6f5f1" in css.lower()
    assert "#0b6e66" in css.lower()
    assert "Newsreader" in css

    # Phase 5.1 full-width curriculum, upload strip, and Voice Studio layout markers
    for marker in (
        "leToggleUploadBtn",
        "leUploadPanel",
        "leRoadmapSection",
        "leResumeRoadmapBtn",
        "leToggleAllChaptersBtn",
        "curriculum-grid",
        "chapter-accordion-list",
        "vs-work-grid",
        "materials-card-grid",
        "topic-banner",
    ):
        assert marker in dashboard_html, f"Missing Phase 5.1 marker: {marker}"

    for css_marker in (
        "--workspace-max",
        ".curriculum-grid",
        ".chapter-accordion",
        ".module-accordion",
        ".vs-work-grid",
        ".assessment-panel",
        "prefers-reduced-motion",
    ):
        assert css_marker in css, f"Missing Phase 5.1 CSS rule: {css_marker}"

    # Zero unsafe innerHTML / outerHTML / secrets across ALL JS modules
    for js_name in ("main.js", "learning.js", "voice_studio.js"):
        source = (root / "frontend" / "static" / "js" / js_name).read_text(encoding="utf-8")
        assert ".innerHTML" not in source, f"Unsafe .innerHTML found in {js_name}"
        assert "outerHTML" not in source, f"Unsafe outerHTML found in {js_name}"
        assert "SARVAM_API_KEY" not in source, f"Secret reference found in {js_name}"
