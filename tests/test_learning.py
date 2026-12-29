"""Phase 3 tests for PDF processing, document understanding, roadmaps, learning, assessments & progress.

All Sarvam AI calls are mocked; no real API credits are consumed.
All files are stored inside pytest's isolated tmp_path directory.
"""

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
from backend.models.learning import LearningMaterial, LearningProgress
from backend.services.document_service import (
    resolve_safe_storage_path,
    retrieve_relevant_context,
)
from backend.services.learning_service import generate_learning_roadmap
from backend.services.sarvam_client import SarvamValidationError


def _fake_chat_response(content: str) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


def _build_pdf_bytes(pages_text: list[str], *, encrypt_password: str | None = None) -> bytes:
    """Create a real, valid in-memory PDF containing extractable text on each page."""
    writer = PdfWriter()
    for text in pages_text:
        page = writer.add_blank_page(width=612, height=792)
        if text:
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
    if encrypt_password:
        writer.encrypt(encrypt_password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


SAMPLE_STRUCTURE_JSON = {
    "title": "Introduction to Machine Learning",
    "subject": "Machine Learning",
    "chapters": [
        {
            "title": "Foundations of Machine Learning",
            "summary": "Core definition and types of ML systems.",
            "page_range": "1-1",
            "inferred": False,
            "topics": [
                {
                    "title": "Supervised Learning",
                    "subtopics": ["Regression", "Classification"],
                    "important_concepts": ["labeled data", "loss function"],
                    "prerequisites": ["Basic statistics"],
                    "difficulty": "easy",
                    "inferred": False,
                },
                {
                    "title": "Unsupervised Learning",
                    "subtopics": ["Clustering"],
                    "important_concepts": ["unlabeled data", "k-means"],
                    "prerequisites": ["Supervised Learning"],
                    "difficulty": "medium",
                    "inferred": False,
                },
            ],
        }
    ],
    "important_concepts": ["labeled data", "model evaluation", "generalization"],
    "prerequisites": ["Python", "Linear Algebra"],
    "suggested_learning_sequence": ["Supervised Learning", "Unsupervised Learning"],
    "uncertain_or_inferred": [],
}

SAMPLE_ROADMAP_JSON = {
    "title": "ML Interview Prep Roadmap",
    "summary": "Structured path grounded in uploaded ML notes.",
    "modules": [
        {
            "title": "Module 1: Core ML Paradigms",
            "description": "Understand supervised vs unsupervised approaches.",
            "prerequisites": ["Python basics"],
            "objectives": ["Differentiate supervised and unsupervised learning"],
            "estimated_minutes": 45,
            "difficulty": "easy",
            "topics": [
                {
                    "title": "Supervised Learning",
                    "description": "Training models using labeled input-output pairs.",
                    "key_concepts": ["labeled data", "regression", "classification"],
                    "difficulty": "easy",
                    "estimated_minutes": 20,
                },
                {
                    "title": "Unsupervised Learning",
                    "description": "Discovering patterns from unlabeled data.",
                    "key_concepts": ["clustering", "dimensionality reduction"],
                    "difficulty": "medium",
                    "estimated_minutes": 25,
                },
            ],
        }
    ],
}


@pytest.fixture()
def app(tmp_path):
    application = create_app("testing")
    application.config["UPLOAD_FOLDER"] = str(tmp_path / "uploads")
    application.config["SARVAM_API_KEY"] = "sk_fake_phase3_key"
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def _register(client, username: str, email: str, password: str = "Password123!"):
    resp = client.post(
        "/api/register",
        json={"username": username, "email": email, "password": password},
    )
    assert resp.status_code == 201
    return resp.get_json()["user"]


def _upload_sample_pdf(client, filename="ml_notes.pdf", title="ML Notes"):
    pdf_bytes = _build_pdf_bytes(
        [
            "Chapter 1 Machine Learning. Supervised learning uses labeled data for classification and regression tasks.",
            "Chapter 2 Unsupervised learning finds clusters in unlabeled data using algorithms like k-means clustering.",
        ]
    )
    return client.post(
        "/api/materials/upload",
        data={
            "file": (io.BytesIO(pdf_bytes), filename, "application/pdf"),
            "title": title,
            "language": "en-IN",
        },
        content_type="multipart/form-data",
    )


def _setup_full_roadmap(client, monkeypatch):
    upload_resp = _upload_sample_pdf(client)
    assert upload_resp.status_code == 201
    material_id = upload_resp.get_json()["material"]["id"]

    mock_client = MagicMock()
    mock_client.chat.completions_v2.side_effect = [
        _fake_chat_response(json.dumps(SAMPLE_STRUCTURE_JSON)),
        _fake_chat_response(json.dumps(SAMPLE_ROADMAP_JSON)),
    ]
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    proc_resp = client.post(f"/api/materials/{material_id}/process")
    assert proc_resp.status_code == 200

    rm_resp = client.post(
        f"/api/materials/{material_id}/roadmap",
        json={
            "learning_goal": "Prepare for ML fundamentals interview",
            "available_time": "2 hours/day",
            "current_knowledge": "Beginner",
        },
    )
    assert rm_resp.status_code == 201
    roadmap = rm_resp.get_json()["roadmap"]
    return material_id, roadmap, mock_client


# ---------------------------------------------------------------------------
# Auth protection
# ---------------------------------------------------------------------------

def test_phase3_endpoints_require_authentication(client):
    assert client.post("/api/materials/upload").status_code == 401
    assert client.get("/api/materials").status_code == 401
    assert client.get("/api/materials/1").status_code == 401
    assert client.delete("/api/materials/1").status_code == 401
    assert client.post("/api/materials/1/process").status_code == 401
    assert client.post("/api/materials/1/roadmap", json={}).status_code == 401
    assert client.get("/api/materials/1/roadmap").status_code == 401
    assert client.get("/api/roadmaps/1").status_code == 401
    assert client.post("/api/learning/explain", json={}).status_code == 401
    assert client.get("/api/learning/modules/1").status_code == 401
    assert client.get("/api/learning/topics/1").status_code == 401
    assert client.post("/api/learning/topics/1/questions", json={}).status_code == 401
    assert client.post("/api/learning/topics/1/evaluate", json={}).status_code == 401
    assert client.get("/api/assessments/1/results").status_code == 401
    assert client.post("/api/learning/topics/1/complete").status_code == 401
    assert client.get("/api/progress").status_code == 401


# ---------------------------------------------------------------------------
# Document upload, validation, path safety, OCR detection & deletion
# ---------------------------------------------------------------------------

def test_pdf_upload_validation_rejects_unsafe_and_invalid_files(client):
    _register(client, "uploader", "uploader@example.com")

    assert client.post("/api/materials/upload").status_code == 400

    wrong_ext = client.post(
        "/api/materials/upload",
        data={"file": (io.BytesIO(b"%PDF-1.4 fake"), "notes.txt", "text/plain")},
        content_type="multipart/form-data",
    )
    assert wrong_ext.status_code == 400

    fake_sig = client.post(
        "/api/materials/upload",
        data={"file": (io.BytesIO(b"not a real pdf"), "fake.pdf", "application/pdf")},
        content_type="multipart/form-data",
    )
    assert fake_sig.status_code == 400

    corrupted = client.post(
        "/api/materials/upload",
        data={"file": (io.BytesIO(b"%PDF-1.7\ngarbage-corrupt-body"), "bad.pdf", "application/pdf")},
        content_type="multipart/form-data",
    )
    assert corrupted.status_code == 400

    encrypted_bytes = _build_pdf_bytes(["Secret protected page content for encryption test."], encrypt_password="pw")
    encrypted = client.post(
        "/api/materials/upload",
        data={"file": (io.BytesIO(encrypted_bytes), "locked.pdf", "application/pdf")},
        content_type="multipart/form-data",
    )
    assert encrypted.status_code == 400
    assert "encrypted" in encrypted.get_json()["message"].lower()


def test_scanned_pdf_flags_ocr_required_and_blocks_processing(client):
    _register(client, "scanner", "scanner@example.com")
    blank_pdf = _build_pdf_bytes(["", ""])
    resp = client.post(
        "/api/materials/upload",
        data={"file": (io.BytesIO(blank_pdf), "scanned.pdf", "application/pdf")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 201
    mat = resp.get_json()["material"]
    assert mat["ocr_required"] is True
    assert mat["processing_status"] == "failed"
    assert "ocr" in mat["processing_error"].lower()

    proc = client.post(f"/api/materials/{mat['id']}/process")
    assert proc.status_code == 400
    assert "ocr" in proc.get_json()["message"].lower()


def test_upload_list_get_and_delete_removes_physical_file(app, client):
    _register(client, "alice", "alice@example.com")
    upload_resp = _upload_sample_pdf(client, filename="../../evil_notes.pdf", title="Safe ML Notes")
    assert upload_resp.status_code == 201
    mat_data = upload_resp.get_json()["material"]
    assert mat_data["title"] == "Safe ML Notes"
    assert mat_data["page_count"] == 2
    assert mat_data["processing_status"] == "uploaded"
    assert ".." not in mat_data["original_filename"]

    with app.app_context():
        mat_row = db.session.get(LearningMaterial, mat_data["id"])
        stored_path = Path(app.config["UPLOAD_FOLDER"]) / mat_row.internal_filename
        assert stored_path.exists()
        assert stored_path.name != mat_row.original_filename

        with pytest.raises(SarvamValidationError):
            resolve_safe_storage_path("../escape.pdf")

    listed = client.get("/api/materials")
    assert listed.status_code == 200
    assert len(listed.get_json()["materials"]) == 1

    detail = client.get(f"/api/materials/{mat_data['id']}")
    assert detail.status_code == 200

    deleted = client.delete(f"/api/materials/{mat_data['id']}")
    assert deleted.status_code == 200
    assert not stored_path.exists()
    assert client.get(f"/api/materials/{mat_data['id']}").status_code == 404


# ---------------------------------------------------------------------------
# User isolation
# ---------------------------------------------------------------------------

def test_strict_user_isolation_across_all_resources(app, client, monkeypatch):
    _register(client, "owner", "owner@example.com")
    material_id, roadmap, _mock = _setup_full_roadmap(client, monkeypatch)
    module_id = roadmap["modules"][0]["id"]
    topic_id = roadmap["modules"][0]["topics"][0]["id"]
    client.post("/api/logout")

    # Log in as a completely separate user
    _register(client, "intruder", "intruder@example.com")
    assert client.get("/api/materials").get_json()["materials"] == []
    assert client.get(f"/api/materials/{material_id}").status_code == 404
    assert client.delete(f"/api/materials/{material_id}").status_code == 404
    assert client.post(f"/api/materials/{material_id}/process").status_code == 404
    assert client.post(f"/api/materials/{material_id}/roadmap", json={}).status_code == 404
    assert client.get(f"/api/materials/{material_id}/roadmap").status_code == 404
    assert client.get(f"/api/roadmaps/{roadmap['id']}").status_code == 404
    assert client.get(f"/api/learning/modules/{module_id}").status_code == 404
    assert client.get(f"/api/learning/topics/{topic_id}").status_code == 404
    assert client.post(f"/api/learning/topics/{topic_id}/questions", json={}).status_code == 404
    assert client.post(f"/api/learning/topics/{topic_id}/evaluate", json={}).status_code == 404
    assert client.post(f"/api/learning/topics/{topic_id}/complete").status_code == 404
    assert client.post("/api/learning/explain", json={"topic_id": topic_id}).status_code == 404


# ---------------------------------------------------------------------------
# Document understanding & multi-chunk merge
# ---------------------------------------------------------------------------

def test_document_understanding_and_multichunk_merge(client, monkeypatch):
    _register(client, "reader", "reader@example.com")
    big_page = "Supervised learning uses labeled datasets to train predictive models. " * 90
    pdf_bytes = _build_pdf_bytes([big_page, big_page])
    up = client.post(
        "/api/materials/upload",
        data={"file": (io.BytesIO(pdf_bytes), "long.pdf", "application/pdf")},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    mat_id = up.get_json()["material"]["id"]

    mock_client = MagicMock()
    mock_client.chat.completions_v2.return_value = _fake_chat_response(
        json.dumps(SAMPLE_STRUCTURE_JSON)
    )
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    proc = client.post(f"/api/materials/{mat_id}/process")
    assert proc.status_code == 200
    structure = proc.get_json()["structure"]
    assert structure["chunks_analyzed"] >= 2
    assert structure["subject"] == "Machine Learning"
    # Multi-chunk path invokes chunk analyses + 1 merge call
    assert mock_client.chat.completions_v2.call_count == structure["chunks_analyzed"] + 1


# ---------------------------------------------------------------------------
# Roadmap, grounded learning, adaptive assessment & progress tracking
# ---------------------------------------------------------------------------

def test_generate_learning_roadmap_requires_structure(app, monkeypatch):
    with app.app_context():
        with pytest.raises(SarvamValidationError):
            generate_learning_roadmap({}, "Goal", "1h/day", "Beginner")


def test_full_end_to_end_learning_and_progress_flow(app, client, monkeypatch):
    _register(client, "student", "student@example.com")
    material_id, roadmap, mock_client = _setup_full_roadmap(client, monkeypatch)
    module_id = roadmap["modules"][0]["id"]
    topic_id = roadmap["modules"][0]["topics"][0]["id"]

    # Roadmap persists after logout & re-login
    client.post("/api/logout")
    assert client.post("/api/login", json={"email": "student@example.com", "password": "Password123!"}).status_code == 200
    saved_rm = client.get(f"/api/materials/{material_id}/roadmap")
    assert saved_rm.status_code == 200
    assert saved_rm.get_json()["roadmap"]["id"] == roadmap["id"]
    assert client.get(f"/api/roadmaps/{roadmap['id']}").status_code == 200
    assert client.get(f"/api/learning/modules/{module_id}").status_code == 200

    # Grounded explanation using uploaded PDF
    mock_client.chat.completions_v2.side_effect = None
    mock_client.chat.completions_v2.return_value = _fake_chat_response(
        json.dumps(
            {
                "simple_explanation": "Supervised learning teaches a model from labeled examples.",
                "technical_explanation": "Optimizes a loss function over paired (x, y) data.",
                "practical_example": "Predicting house prices from historical labeled sales.",
                "important_concepts": ["labeled data", "regression", "classification"],
                "short_recap": "Models learn mappings from inputs to known outputs.",
            }
        )
    )
    exp_resp = client.post(
        "/api/learning/explain",
        json={"topic_id": topic_id, "language": "te-en"},
    )
    assert exp_resp.status_code == 200
    exp = exp_resp.get_json()["explanation"]
    assert exp["has_sufficient_source"] is True
    assert 1 in exp["matched_pages"]

    # Insufficient source test
    insuff_resp = client.post(
        "/api/learning/explain",
        json={"material_id": material_id, "topic": "Quantum Cryptography Algorithms", "language": "en-IN"},
    )
    assert insuff_resp.status_code == 200
    assert insuff_resp.get_json()["explanation"]["has_sufficient_source"] is False

    # Generate adaptive questions
    mock_client.chat.completions_v2.return_value = _fake_chat_response(
        json.dumps(
            {
                "questions": [
                    {
                        "question": "How does supervised learning differ from unsupervised learning?",
                        "expected_concepts": ["labeled data", "target output"],
                        "difficulty": "medium",
                        "reference_points": ["Supervised uses labeled targets."],
                    }
                ]
            }
        )
    )
    q_resp = client.post(
        f"/api/learning/topics/{topic_id}/questions",
        json={"difficulty": "medium", "count": 1},
    )
    assert q_resp.status_code == 201
    assessment = q_resp.get_json()["assessment"]
    assessment_id = assessment["id"]

    # Submit Telugu-English code-mixed answer and verify deterministic weighted score + feedback
    mock_client.chat.completions_v2.side_effect = [
        _fake_chat_response(
            json.dumps(
                {
                    "correctness_score": 90,
                    "concept_coverage_score": 80,
                    "concept_coverage": "Explained labeled data clearly.",
                    "missing_concepts": ["loss function"],
                    "technical_accuracy_score": 85,
                    "technical_accuracy": "Accurate distinction.",
                    "clarity_score": 90,
                    "clarity": "Easy to understand.",
                    "improvement_suggestions": ["Mention loss minimization."],
                    "overall_score": 5,  # intentionally bogus to prove deterministic override
                }
            )
        ),
        _fake_chat_response("Great explanation! Adding a quick note on loss functions will make it even stronger."),
    ]
    eval_resp = client.post(
        f"/api/learning/topics/{topic_id}/evaluate",
        json={
            "assessment_id": assessment_id,
            "question_index": 0,
            "student_answer": "Supervised learning lo labeled data use chestham, unsupervised lo labels undavu.",
            "language": "te-en",
        },
    )
    assert eval_resp.status_code == 201
    res = eval_resp.get_json()["result"]
    assert res["overall_score"] == 86
    assert "Great explanation" in res["feedback_text"]

    # Fetch saved assessment results
    res_list = client.get(f"/api/assessments/{assessment_id}/results")
    assert res_list.status_code == 200
    assert len(res_list.get_json()["results"]) == 1

    # Mark topic complete twice (must be idempotent, no duplicate LearningProgress rows)
    assert client.post(f"/api/learning/topics/{topic_id}/complete").status_code == 200
    assert client.post(f"/api/learning/topics/{topic_id}/complete").status_code == 200

    with app.app_context():
        count_rows = db.session.query(LearningProgress).filter_by(topic_id=topic_id).count()
        assert count_rows == 1

    # Verify live persisted progress metrics
    prog = client.get("/api/progress").get_json()["progress"]
    assert prog["total_documents"] == 1
    assert prog["processed_documents"] == 1
    assert prog["total_modules"] == 1
    assert prog["total_topics"] == 2
    assert prog["completed_topics"] == 1
    assert prog["assessment_attempts"] == 1
    assert prog["average_score"] == 86.0
    assert prog["overall_completion_percent"] == 50


def test_keyword_retrieval_handles_empty_pages():
    res = retrieve_relevant_context([{"page": 1, "text": ""}], "Neural Networks")
    assert res["has_sufficient_context"] is False
    assert res["matched_pages"] == []
