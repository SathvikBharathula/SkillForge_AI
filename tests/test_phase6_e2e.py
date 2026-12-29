"""Phase 6 Stage B — End-to-End, Security, Reliability & Production Config Tests.

All external Sarvam AI SDK calls are strictly mocked; zero live API credits are consumed.
All databases and uploaded files live inside isolated in-memory / tmp_path locations.
"""

from __future__ import annotations

import base64
import io
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sarvamai.errors import ServiceUnavailableError

from backend import create_app
from backend.extensions import db
from backend.models.learning import (
    Assessment,
    AssessmentResult,
    LearningMaterial,
    LearningModule,
    LearningProgress,
    LearningRoadmap,
    LearningTopic,
)
from backend.services.document_service import (
    delete_material_record,
    resolve_safe_storage_path,
)
from backend.services.learning_service import (
    explain_topic_with_material,
    generate_topic_questions,
    mark_topic_completed,
)
from backend.services.sarvam_client import (
    SarvamInvalidResponseError,
    SarvamValidationError,
    map_sarvam_exception,
)
from config import ProductionConfig


def _chat_resp(content: str, finish_reason: str = "stop") -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason=finish_reason,
                message=SimpleNamespace(content=content),
            )
        ]
    )


def _build_pdf(text: str) -> bytes:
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
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 50 720 Td ({escaped}) Tj ET".encode("latin-1", "replace"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _sample_structure() -> dict:
    return {
        "title": "ML Units IV and V",
        "subject": "Machine Learning",
        "chapters": [
            {
                "title": "UNIT IV: Ensemble Learning",
                "summary": "Combining weak learners to reduce variance and bias.",
                "page_range": "1-1",
                "inferred": False,
                "topics": [
                    {
                        "title": "Bagging",
                        "subtopics": ["Bootstrap sampling"],
                        "important_concepts": ["variance reduction", "bootstrap"],
                        "prerequisites": ["Decision Trees"],
                        "difficulty": "medium",
                        "inferred": False,
                    },
                    {
                        "title": "Boosting",
                        "subtopics": ["AdaBoost"],
                        "important_concepts": ["bias reduction", "sequential training"],
                        "prerequisites": ["Bagging"],
                        "difficulty": "hard",
                        "inferred": False,
                    },
                ],
            }
        ],
        "important_concepts": ["variance reduction", "bias reduction"],
        "prerequisites": ["Decision Trees"],
        "suggested_learning_sequence": ["Bagging", "Boosting"],
        "uncertain_or_inferred": [],
    }


def _sample_roadmap() -> dict:
    return {
        "title": "ML Units IV and V Roadmap",
        "subject": "Machine Learning",
        "summary": "Exam prep roadmap covering bagging and boosting.",
        "modules": [
            {
                "title": "Module 1: Ensemble Learning",
                "description": "Master bagging and boosting.",
                "prerequisites": ["Decision Trees"],
                "objectives": ["Compare bagging and boosting"],
                "estimated_minutes": 45,
                "difficulty": "medium",
                "topics": [
                    {
                        "title": "Bagging",
                        "description": "Bootstrap aggregating lowers variance.",
                        "key_concepts": ["bootstrap", "variance reduction"],
                        "difficulty": "medium",
                        "estimated_minutes": 20,
                    },
                    {
                        "title": "Boosting",
                        "description": "Sequential residual training lowers bias.",
                        "key_concepts": ["sequential training", "bias reduction"],
                        "difficulty": "hard",
                        "estimated_minutes": 25,
                    },
                ],
            }
        ],
    }


def _sample_explanation() -> dict:
    return {
        "simple_explanation": "Bagging trains multiple models on bootstrap samples and averages them.",
        "technical_explanation": "Bootstrap aggregating reduces estimator variance without raising bias.",
        "practical_example": "Random Forests apply bagging to decision trees.",
        "important_concepts": ["bootstrap sampling", "variance reduction"],
        "short_recap": "Train in parallel on resampled data and aggregate.",
    }


def _sample_questions() -> dict:
    return {
        "questions": [
            {
                "question": "How does bagging reduce variance?",
                "expected_concepts": ["bootstrap sampling", "parallel training", "averaging"],
                "difficulty": "medium",
                "reference_points": ["Averages predictions from independent bootstrap trees."],
            }
        ]
    }


def _sample_eval() -> dict:
    return {
        "correctness_score": 90,
        "correctness": "Correct explanation of parallel bootstrap training.",
        "concept_coverage_score": 80,
        "concept_coverage": "Covered bootstrap sampling and variance averaging.",
        "missing_concepts": ["out-of-bag error"],
        "technical_accuracy_score": 85,
        "technical_accuracy": "Technically sound.",
        "clarity_score": 90,
        "clarity": "Clear code-mixed phrasing.",
        "strengths": ["Strong grasp of bootstrap sampling"],
        "improvement_suggestions": ["Mention out-of-bag error estimation."],
        "feedback": "Great grasp of bagging! Revise out-of-bag error next.",
        "overall_score": 86,
    }


@pytest.fixture()
def app(tmp_path):
    application = create_app("testing")
    application.config["UPLOAD_FOLDER"] = str(tmp_path / "uploads")
    application.config["SARVAM_API_KEY"] = "sk_fake_phase6_test_key"
    application.config["SARVAM_TTS_SPEAKER"] = "kavitha_te_conversation"
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def _register_user(client, username="p6_learner", email="p6@example.com", password="Password123!"):
    resp = client.post(
        "/api/register",
        json={"username": username, "email": email, "password": password},
    )
    assert resp.status_code == 201
    return resp.get_json()["user"]


# ---------------------------------------------------------------------------
# End-to-End Journeys 1–10
# ---------------------------------------------------------------------------


def test_complete_e2e_learning_and_voice_journeys(app, client, monkeypatch):
    # Journey 1: Register -> Logout -> Login -> Dashboard -> Empty Analytics (Journey 10)
    user_a = _register_user(client)
    assert user_a["username"] == "p6_learner"
    assert client.post("/api/logout").status_code == 200
    assert client.get("/dashboard").status_code == 302
    assert client.get("/api/progress").status_code == 401

    login_resp = client.post(
        "/api/login",
        json={"email": "p6@example.com", "password": "Password123!"},
    )
    assert login_resp.status_code == 200
    assert client.get("/dashboard").status_code == 200

    empty_progress = client.get("/api/progress").get_json()["progress"]
    assert empty_progress["total_documents"] == 0
    assert empty_progress["total_modules"] == 0
    assert empty_progress["total_topics"] == 0
    assert empty_progress["average_score"] == 0.0
    assert empty_progress["module_progress"] == []
    assert empty_progress["score_history"] == []
    assert empty_progress["recommended_next_action"]["type"] == "upload"

    # Journey 2: Upload PDF -> Analyze -> Structure persisted
    pdf_bytes = _build_pdf(
        "Ensemble learning uses Bagging with bootstrap sampling to reduce variance and Boosting to reduce bias."
    )
    up_resp = client.post(
        "/api/materials/upload",
        data={"file": (io.BytesIO(pdf_bytes), "ml_units.pdf", "application/pdf"), "title": "ML Units IV & V"},
        content_type="multipart/form-data",
    )
    assert up_resp.status_code == 201
    material_id = up_resp.get_json()["material"]["id"]

    mock_client = MagicMock()
    mock_client.chat.completions_v2.side_effect = [
        _chat_resp(json.dumps(_sample_structure())),
        _chat_resp(json.dumps(_sample_roadmap())),
        _chat_resp(json.dumps(_sample_explanation())),
        _chat_resp(json.dumps(_sample_questions())),
        _chat_resp(json.dumps(_sample_eval())),
        _chat_resp("Great explanation of bagging! Revise out-of-bag error."),
        # Voice evaluation (different answer)
        _chat_resp(json.dumps({**_sample_eval(), "correctness_score": 70, "concept_coverage_score": 60, "technical_accuracy_score": 65, "clarity_score": 70})),
        _chat_resp("Good spoken attempt; cover parallel averaging explicitly."),
    ]
    mock_client.speech_to_text.transcribe.return_value = SimpleNamespace(
        request_id="req_stt_p6",
        transcript="Bagging lo bootstrap samples teesukoni parallel models train chesi variance taggistamu.",
        language_code="te-IN",
        language_probability=0.96,
    )
    mock_client.text_to_speech.convert.return_value = SimpleNamespace(
        request_id="req_tts_p6",
        audios=[base64.b64encode(b"RIFFp6wavdata").decode("ascii")],
    )
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)
    monkeypatch.setattr("backend.services.speech_service.get_sarvam_client", lambda: mock_client)
    monkeypatch.setattr("backend.services.tts_service.get_sarvam_client", lambda: mock_client)

    proc_resp = client.post(f"/api/materials/{material_id}/process")
    assert proc_resp.status_code == 200
    assert proc_resp.get_json()["material"]["processing_status"] == "completed"
    assert proc_resp.get_json()["structure"]["chapters"][0]["title"] == "UNIT IV: Ensemble Learning"

    # Journey 3: Generate roadmap -> Persist -> Duplicate idempotency
    rm_payload = {
        "learning_goal": "Ace ML interviews",
        "available_time": "2 days",
        "current_knowledge": "Intermediate",
    }
    rm_resp = client.post(f"/api/materials/{material_id}/roadmap", json=rm_payload)
    assert rm_resp.status_code == 201
    roadmap = rm_resp.get_json()["roadmap"]
    assert len(roadmap["modules"]) == 1
    topic_bagging_id = roadmap["modules"][0]["topics"][0]["id"]
    topic_boosting_id = roadmap["modules"][0]["topics"][1]["id"]

    # Repeat identical request returns same roadmap without duplicating modules/topics
    rm_dup = client.post(f"/api/materials/{material_id}/roadmap", json=rm_payload)
    assert rm_dup.status_code == 201
    assert rm_dup.get_json()["roadmap"]["id"] == roadmap["id"]
    with app.app_context():
        assert db.session.query(LearningRoadmap).count() == 1
        assert db.session.query(LearningModule).count() == 1
        assert db.session.query(LearningTopic).count() == 2

    # Journey 4: Open topic -> Grounded explanation (uses reasoning_effort="none")
    topic_detail = client.get(f"/api/learning/topics/{topic_bagging_id}")
    assert topic_detail.status_code == 200
    exp_resp = client.post(
        "/api/learning/explain",
        json={"topic_id": topic_bagging_id, "language": "en-IN"},
    )
    assert exp_resp.status_code == 200
    exp_data = exp_resp.get_json()["explanation"]
    assert exp_data["has_sufficient_source"] is True
    assert "bootstrap" in exp_data["simple_explanation"].lower()
    exp_call_kwargs = mock_client.chat.completions_v2.call_args_list[2].kwargs
    assert exp_call_kwargs.get("reasoning_effort") == "none"

    # Journey 5: Practice questions (uses reasoning_effort="none") -> Evaluate
    q_resp = client.post(
        f"/api/learning/topics/{topic_bagging_id}/questions",
        json={"difficulty": "medium", "count": 1},
    )
    assert q_resp.status_code == 201
    assessment_id = q_resp.get_json()["assessment"]["id"]
    q_call_kwargs = mock_client.chat.completions_v2.call_args_list[3].kwargs
    assert q_call_kwargs.get("reasoning_effort") == "none"

    text_answer = "Bootstrap sampling trains parallel trees and averages predictions to lower variance."
    eval_resp = client.post(
        f"/api/learning/topics/{topic_bagging_id}/evaluate",
        json={
            "assessment_id": assessment_id,
            "question_index": 0,
            "student_answer": text_answer,
            "language": "en-IN",
            "include_feedback": True,
        },
    )
    assert eval_resp.status_code == 201
    first_result = eval_resp.get_json()["result"]
    assert first_result["overall_score"] == 86

    # Journey 6: Duplicate submission idempotency & topic completion idempotency
    dup_eval = client.post(
        f"/api/learning/topics/{topic_bagging_id}/evaluate",
        json={
            "assessment_id": assessment_id,
            "question_index": 0,
            "student_answer": text_answer,
            "language": "en-IN",
            "include_feedback": True,
        },
    )
    assert dup_eval.status_code == 201
    assert dup_eval.get_json()["result"]["id"] == first_result["id"]
    with app.app_context():
        assert db.session.query(AssessmentResult).count() == 1

    # Journey 7 & 8: Voice STT -> Evaluate transcript -> Progress updates -> TTS spoken feedback
    stt_resp = client.post(
        "/api/ai/transcribe",
        data={"audio": (io.BytesIO(b"\x1a\x45\xdf\xa3webmbytes"), "answer.webm", "audio/webm"), "mode": "codemix"},
        content_type="multipart/form-data",
    )
    assert stt_resp.status_code == 200
    transcript = stt_resp.get_json()["transcription"]["transcript"]

    voice_eval = client.post(
        f"/api/learning/topics/{topic_bagging_id}/evaluate",
        json={
            "assessment_id": assessment_id,
            "question_index": 0,
            "student_answer": transcript,
            "language": "te-IN",
            "include_feedback": True,
        },
    )
    assert voice_eval.status_code == 201
    voice_result = voice_eval.get_json()["result"]
    assert voice_result["id"] != first_result["id"]

    llm_calls_before_tts = mock_client.chat.completions_v2.call_count
    tts_resp = client.post(
        "/api/ai/speak",
        json={
            "text": voice_result["feedback_text"],
            "language_code": "te-IN",
            "speaker": "kavitha_te_conversation",
        },
    )
    assert tts_resp.status_code == 200
    assert tts_resp.mimetype == "audio/wav"
    assert mock_client.chat.completions_v2.call_count == llm_calls_before_tts

    # Complete Bagging twice (no duplicate progress rows)
    assert client.post(f"/api/learning/topics/{topic_bagging_id}/complete").status_code == 200
    assert client.post(f"/api/learning/topics/{topic_bagging_id}/complete").status_code == 200
    with app.app_context():
        assert db.session.query(LearningProgress).filter_by(topic_id=topic_bagging_id).count() == 1

    # Journey 10: Analytics reflects exact persisted data
    prog = client.get("/api/progress").get_json()["progress"]
    assert prog["total_documents"] == 1
    assert prog["total_modules"] == 1
    assert prog["total_topics"] == 2
    assert prog["completed_topics"] == 1
    assert prog["pending_topics"] == 1
    assert prog["overall_completion_percent"] == 50
    assert prog["assessment_attempts"] == 2
    expected_avg = round((first_result["overall_score"] + voice_result["overall_score"]) / 2, 1)
    assert prog["average_score"] == expected_avg
    assert prog["continue_topic"]["id"] == topic_boosting_id
    assert len(prog["score_history"]) == 2

    # Journey 9: Ownership isolation + deletion removes DB rows and physical PDF
    with app.app_context():
        mat_row = db.session.get(LearningMaterial, material_id)
        stored_path = Path(app.config["UPLOAD_FOLDER"]) / mat_row.internal_filename
        assert stored_path.exists()

    client.post("/api/logout")
    _register_user(client, username="p6_other", email="other6@example.com")
    assert client.get(f"/api/materials/{material_id}").status_code == 404
    assert client.delete(f"/api/materials/{material_id}").status_code == 404

    client.post("/api/logout")
    assert client.post("/api/login", json={"email": "p6@example.com", "password": "Password123!"}).status_code == 200
    assert client.delete(f"/api/materials/{material_id}").status_code == 200
    assert not stored_path.exists()
    with app.app_context():
        assert db.session.query(LearningMaterial).count() == 0
        assert db.session.query(LearningRoadmap).count() == 0
        assert db.session.query(LearningModule).count() == 0
        assert db.session.query(LearningTopic).count() == 0
        assert db.session.query(Assessment).count() == 0
        assert db.session.query(AssessmentResult).count() == 0


def test_voice_and_learning_js_progress_sync_event_contract():
    root = Path(__file__).resolve().parent.parent
    voice_js = (root / "frontend" / "static" / "js" / "voice_studio.js").read_text(encoding="utf-8")
    learning_js = (root / "frontend" / "static" / "js" / "learning.js").read_text(encoding="utf-8")

    assert "skillforge:evaluation-saved" in voice_js
    assert "skillforge:evaluation-saved" in learning_js
    assert "Network error" in learning_js
    assert "session has expired" in learning_js
    assert "session has expired" in voice_js


# ---------------------------------------------------------------------------
# Security Regression Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_csrf_guard_blocks_cross_origin_mutating_api_requests(client, method):
    resp = client.open(
        "/api/logout",
        method=method,
        headers={"Origin": "https://evil.example"},
    )
    assert resp.status_code == 403
    assert resp.get_json()["code"] == "csrf_origin_mismatch"

    referer_resp = client.open(
        "/api/logout",
        method=method,
        headers={"Referer": "https://evil.example/attack"},
    )
    assert referer_resp.status_code == 403
    assert referer_resp.get_json()["code"] == "csrf_origin_mismatch"


def test_csrf_guard_allows_same_origin_and_no_origin_requests(client):
    same_origin = client.post(
        "/api/logout",
        headers={"Origin": "http://localhost"},
    )
    assert same_origin.status_code == 200

    no_origin = client.post("/api/logout")
    assert no_origin.status_code == 200


def test_protected_endpoints_reject_unauthenticated_clients(client):
    checks = [
        ("GET", "/api/me"),
        ("GET", "/api/dashboard"),
        ("GET", "/api/progress"),
        ("GET", "/api/materials"),
        ("POST", "/api/materials/upload"),
        ("GET", "/api/ai/status"),
        ("POST", "/api/ai/explain"),
        ("POST", "/api/ai/transcribe"),
        ("POST", "/api/ai/speak"),
    ]
    for method, path in checks:
        resp = client.open(path, method=method)
        assert resp.status_code == 401, f"Expected 401 for {method} {path}, got {resp.status_code}"


def test_upload_path_traversal_is_blocked(app):
    with app.app_context():
        for bad_name in ("../escape.pdf", "..\\escape.pdf", "sub/file.pdf", ""):
            with pytest.raises(SarvamValidationError):
                resolve_safe_storage_path(bad_name)


def test_security_headers_and_redacted_error_logging(app, client, caplog):
    resp = client.get("/api/health")
    assert resp.headers.get("Permissions-Policy") == "microphone=(self), camera=(), geolocation=()"

    secret = "sk_super_secret_should_never_log"
    with app.app_context():
        with caplog.at_level(logging.WARNING):
            err = map_sarvam_exception(RuntimeError(f"boom with {secret}"), api_key=secret)
        assert err.status_code == 502
        assert secret not in err.message
        assert secret not in caplog.text
        assert "[REDACTED]" in caplog.text


def test_env_example_contains_no_real_api_key():
    root = Path(__file__).resolve().parent.parent
    env_example = (root / ".env.example").read_text(encoding="utf-8")
    assert "SARVAM_API_KEY=" in env_example
    for line in env_example.splitlines():
        if line.startswith("SARVAM_API_KEY="):
            assert line.strip() == "SARVAM_API_KEY="


# ---------------------------------------------------------------------------
# Reliability & LLM Repair/Retry Tests
# ---------------------------------------------------------------------------


def test_explain_and_questions_recover_on_single_json_repair_retry(app, monkeypatch):
    mock_client = MagicMock()
    mock_client.chat.completions_v2.side_effect = [
        _chat_resp("{broken json", finish_reason="length"),
        _chat_resp(json.dumps(_sample_explanation())),
        _chat_resp("not json at all"),
        _chat_resp(json.dumps(_sample_questions())),
    ]
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    from backend.services.llm_service import generate_explanation, generate_questions

    with app.app_context():
        exp = generate_explanation("Bagging", "Bootstrap aggregating reduces variance.", "en-IN")
        assert exp["important_concepts"] == ["bootstrap sampling", "variance reduction"]
        q = generate_questions("Bagging", "medium", 1, "Bootstrap aggregating.")
        assert len(q["questions"]) == 1
        assert mock_client.chat.completions_v2.call_count == 4


def test_explain_fails_safely_after_persistent_malformed_json(app, monkeypatch):
    mock_client = MagicMock()
    mock_client.chat.completions_v2.side_effect = [
        _chat_resp("still broken 1"),
        _chat_resp("still broken 2"),
    ]
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    from backend.services.llm_service import generate_explanation

    with app.app_context():
        with pytest.raises(SarvamInvalidResponseError):
            generate_explanation("Bagging", "Context", "en-IN")
        assert mock_client.chat.completions_v2.call_count == 2


def test_failed_ai_call_leaves_no_partial_assessment_or_progress(app, client, monkeypatch):
    _register_user(client)
    pdf_bytes = _build_pdf("Bagging trains parallel models on bootstrap samples to reduce variance.")
    up = client.post(
        "/api/materials/upload",
        data={"file": (io.BytesIO(pdf_bytes), "ml.pdf", "application/pdf"), "title": "ML"},
        content_type="multipart/form-data",
    )
    mat_id = up.get_json()["material"]["id"]

    mock_client = MagicMock()
    mock_client.chat.completions_v2.side_effect = [
        _chat_resp(json.dumps(_sample_structure())),
        _chat_resp(json.dumps(_sample_roadmap())),
        ServiceUnavailableError(body="upstream down"),
        ServiceUnavailableError(body="upstream down"),
    ]
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    assert client.post(f"/api/materials/{mat_id}/process").status_code == 200
    rm = client.post(
        f"/api/materials/{mat_id}/roadmap",
        json={"learning_goal": "Prep", "available_time": "1 day", "current_knowledge": "Beginner"},
    )
    topic_id = rm.get_json()["roadmap"]["modules"][0]["topics"][0]["id"]

    assert client.post(f"/api/learning/topics/{topic_id}/questions", json={"count": 1}).status_code == 503
    assert (
        client.post(
            f"/api/learning/topics/{topic_id}/evaluate",
            json={
                "question": "Explain bagging.",
                "expected_concepts": ["bootstrap"],
                "student_answer": "Parallel bootstrap trees.",
            },
        ).status_code
        == 503
    )

    with app.app_context():
        assert db.session.query(Assessment).count() == 0
        assert db.session.query(AssessmentResult).count() == 0
        assert db.session.query(LearningProgress).count() == 0
        assert db.session.get(LearningTopic, topic_id).status == "not_started"


def test_transaction_rollbacks_keep_session_and_files_consistent(app, client, monkeypatch):
    _register_user(client)
    pdf_bytes = _build_pdf("Bagging trains parallel models on bootstrap samples to reduce variance.")
    up = client.post(
        "/api/materials/upload",
        data={"file": (io.BytesIO(pdf_bytes), "ml.pdf", "application/pdf"), "title": "ML"},
        content_type="multipart/form-data",
    )
    mat_id = up.get_json()["material"]["id"]

    mock_client = MagicMock()
    mock_client.chat.completions_v2.side_effect = [
        _chat_resp(json.dumps(_sample_structure())),
        _chat_resp(json.dumps(_sample_roadmap())),
        _chat_resp(json.dumps(_sample_explanation())),
        _chat_resp(json.dumps(_sample_questions())),
    ]
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    assert client.post(f"/api/materials/{mat_id}/process").status_code == 200
    rm = client.post(
        f"/api/materials/{mat_id}/roadmap",
        json={"learning_goal": "Prep", "available_time": "1 day", "current_knowledge": "Beginner"},
    )
    topic_id = rm.get_json()["roadmap"]["modules"][0]["topics"][0]["id"]

    with app.app_context():
        mat = db.session.get(LearningMaterial, mat_id)
        topic = db.session.get(LearningTopic, topic_id)
        stored_path = Path(app.config["UPLOAD_FOLDER"]) / mat.internal_filename
        assert stored_path.exists()

        original_commit = db.session.commit
        def _boom():
            raise RuntimeError("simulated db failure")

        monkeypatch.setattr(db.session, "commit", _boom)

        with pytest.raises(RuntimeError, match="simulated db failure"):
            mark_topic_completed(topic)
        with pytest.raises(RuntimeError, match="simulated db failure"):
            explain_topic_with_material(material=mat, topic_title=topic.title, topic_record=topic)
        with pytest.raises(RuntimeError, match="simulated db failure"):
            generate_topic_questions(topic=topic, material=mat, count=1)
        with pytest.raises(RuntimeError, match="simulated db failure"):
            delete_material_record(mat)

        # Physical PDF must NOT be deleted when DB commit fails
        assert stored_path.exists()
        monkeypatch.setattr(db.session, "commit", original_commit)
        assert db.session.get(LearningMaterial, mat_id) is not None


# ---------------------------------------------------------------------------
# Production Configuration Tests
# ---------------------------------------------------------------------------


def test_production_config_validation_and_custom_paths(monkeypatch, tmp_path):
    monkeypatch.setenv("SECRET_KEY", "a-strong-random-production-secret-1234567890")
    ProductionConfig.validate()
    assert ProductionConfig.DEBUG is False
    assert ProductionConfig.SESSION_COOKIE_SECURE is True

    custom_app = create_app("testing")
    custom_uploads = tmp_path / "custom_uploads"
    custom_app.config["UPLOAD_FOLDER"] = str(custom_uploads)
    assert custom_app.config["UPLOAD_FOLDER"] == str(custom_uploads)

    # Verify default dev secret is rejected in production
    monkeypatch.setenv("SECRET_KEY", "skillforge-dev-only-secret-change-in-prod")
    with pytest.raises(ValueError, match="SECRET_KEY"):
        ProductionConfig.validate()
