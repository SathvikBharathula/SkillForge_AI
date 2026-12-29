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


# ---------------------------------------------------------------------------
# Regression tests: robust JSON extraction, truncation, retries & diagnostics
# ---------------------------------------------------------------------------

def _fake_chat_with_finish(content: str, finish_reason: str = "stop") -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason=finish_reason,
                message=SimpleNamespace(content=content),
            )
        ]
    )


def test_json_parser_handles_valid_fenced_and_prose_wrapped_json():
    from backend.services.llm_service import _parse_json_object

    # 1. Valid JSON with BOM and whitespace
    assert _parse_json_object('\ufeff  {"title": "ML", "ok": true}  ') == {"title": "ML", "ok": True}

    # 2. Markdown code fence wrapped in prose
    fenced = 'Sure! Here is the structured outline:\n```json\n{"title": "ML", "chapters": [{"title": "Ch 1"}]}\n```\nHope this helps!'
    assert _parse_json_object(fenced)["title"] == "ML"

    # 3. Leading and trailing explanatory text without fences
    prose = 'Analysis complete. {"title": "Deep Learning", "note": "Uses {braces} safely"} Done.'
    parsed = _parse_json_object(prose)
    assert parsed["title"] == "Deep Learning"
    assert parsed["note"] == "Uses {braces} safely"


def test_document_analysis_recovers_on_single_json_repair_retry(app, client, monkeypatch):
    _register(client, "retry_ok", "retry_ok@example.com")
    mat_id = _upload_sample_pdf(client).get_json()["material"]["id"]

    mock_client = MagicMock()
    mock_client.chat.completions_v2.side_effect = [
        _fake_chat_with_finish("Draft outline without valid JSON braces", finish_reason="stop"),
        _fake_chat_with_finish(json.dumps(SAMPLE_STRUCTURE_JSON), finish_reason="stop"),
    ]
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    resp = client.post(f"/api/materials/{mat_id}/process")
    assert resp.status_code == 200
    assert mock_client.chat.completions_v2.call_count == 2

    # First call disables reasoning tokens and allocates a full 4096 token budget
    first_kwargs = mock_client.chat.completions_v2.call_args_list[0].kwargs
    assert first_kwargs["reasoning_effort"] == "none"
    assert first_kwargs["max_tokens"] == 4096

    with app.app_context():
        mat = db.session.get(LearningMaterial, mat_id)
        assert mat.processing_status == "completed"
        assert mat.subject == "Machine Learning"
        outline = mat.get_structure()
        assert outline["chapters"][0]["title"] == "Foundations of Machine Learning"
        assert outline["chapters"][0]["topics"][0]["subtopics"] == ["Regression", "Classification"]
        assert "labeled data" in outline["important_concepts"]


def test_document_analysis_malformed_json_fails_after_one_retry_and_redacts_secret(
    app, client, monkeypatch, caplog
):
    _register(client, "malformed", "malformed@example.com")
    mat_id = _upload_sample_pdf(client).get_json()["material"]["id"]
    secret = app.config["SARVAM_API_KEY"]

    mock_client = MagicMock()
    mock_client.chat.completions_v2.side_effect = [
        _fake_chat_with_finish(f"not-json {secret} " + ("x" * 400), finish_reason="stop"),
        _fake_chat_with_finish("still-not-json {{{", finish_reason="stop"),
    ]
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    with caplog.at_level("WARNING"):
        resp = client.post(f"/api/materials/{mat_id}/process")

    assert resp.status_code == 502
    assert resp.get_json()["code"] == "sarvam_invalid_response"
    assert mock_client.chat.completions_v2.call_count == 2
    assert secret not in caplog.text
    assert secret not in resp.get_data(as_text=True)

    with app.app_context():
        mat = db.session.get(LearningMaterial, mat_id)
        assert mat.processing_status == "failed"
        assert mat.processing_error


def test_document_analysis_truncated_and_empty_responses_set_status_failed(app, client, monkeypatch):
    _register(client, "trunc_user", "trunc@example.com")
    mat_id = _upload_sample_pdf(client).get_json()["material"]["id"]

    # Truncated JSON (finish_reason="length")
    mock_client = MagicMock()
    mock_client.chat.completions_v2.side_effect = [
        _fake_chat_with_finish('{"title": "ML", "chapters": [{"title": "Ch 1"', finish_reason="length"),
        _fake_chat_with_finish('{"title": "ML", "chapters": [{"title": "Ch 1"', finish_reason="length"),
    ]
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    trunc_resp = client.post(f"/api/materials/{mat_id}/process")
    assert trunc_resp.status_code == 502
    assert trunc_resp.get_json()["code"] == "sarvam_truncated_response"
    with app.app_context():
        mat = db.session.get(LearningMaterial, mat_id)
        assert mat.processing_status == "failed"

    # Empty response (blank content)
    mock_client.chat.completions_v2.side_effect = [
        _fake_chat_with_finish("", finish_reason="stop"),
    ]
    empty_resp = client.post(f"/api/materials/{mat_id}/process")
    assert empty_resp.status_code == 502
    assert empty_resp.get_json()["code"] == "sarvam_empty_response"
    with app.app_context():
        mat = db.session.get(LearningMaterial, mat_id)
        assert mat.processing_status == "failed"


# ---------------------------------------------------------------------------
# Regression tests: alternative keys, nested units, partial chunks & ML PDF
# ---------------------------------------------------------------------------

def test_validate_structure_accepts_alternative_keys_and_nested_units():
    from backend.services.document_understanding_service import _validate_structure

    # Wrapped under "document_analysis" using "units" -> nested "sections" -> string topics
    raw_nested = {
        "document_analysis": {
            "title": "ML Exam Notes",
            "course": "Machine Learning",
            "units": [
                {
                    "unit_title": "UNIT IV – ENSEMBLE LEARNING AND UNSUPERVISED LEARNING",
                    "sections": [
                        {
                            "heading": "Ensemble Learning",
                            "topics": ["Bagging", "Boosting", "Random Forests"],
                        },
                        {
                            "heading": "Unsupervised Learning",
                            "topics": [{"name": "Clustering", "subtopics": ["K-Means Clustering"]}],
                        },
                    ],
                },
                {
                    "name": "UNIT V – REINFORCEMENT LEARNING AND NEURAL NETWORKS",
                    "topics": [
                        {"title": "Markov Decision Processes", "difficulty": "hard"},
                        {"title": "SARSA and Q-Learning", "difficulty": "hard"},
                    ],
                },
            ],
        }
    }
    outline = _validate_structure(raw_nested, "Fallback")
    assert outline["subject"] == "Machine Learning"
    assert len(outline["chapters"]) == 3
    assert "UNIT IV" in outline["chapters"][0]["title"]
    assert "Ensemble Learning" in outline["chapters"][0]["title"]
    assert [t["title"] for t in outline["chapters"][0]["topics"]] == [
        "Bagging",
        "Boosting",
        "Random Forests",
    ]
    assert outline["chapters"][1]["topics"][0]["subtopics"] == ["K-Means Clustering"]
    assert outline["chapters"][2]["title"] == "UNIT V – REINFORCEMENT LEARNING AND NEURAL NETWORKS"

    # Dict-keyed sections fallback
    raw_dict_sections = {
        "title": "Notes",
        "sections": {
            "Neural Networks": ["Biological Neuron", "Artificial Neuron", "Activation Functions"],
        },
    }
    dict_outline = _validate_structure(raw_dict_sections, "Fallback")
    assert len(dict_outline["chapters"]) == 1
    assert dict_outline["chapters"][0]["title"] == "Neural Networks"
    assert len(dict_outline["chapters"][0]["topics"]) == 3


def test_validate_structure_rejects_empty_chapters_and_logs_diagnostics(caplog):
    from backend.services.document_understanding_service import _validate_structure
    from backend.services.sarvam_client import SarvamInvalidResponseError

    with caplog.at_level("WARNING"):
        with pytest.raises(SarvamInvalidResponseError) as exc_info:
            _validate_structure({"title": "Empty Doc", "chapters": []}, "Fallback", page_range="1-2")
    assert "no" in str(exc_info.value).lower() or "not return" in str(exc_info.value).lower()
    assert "missing_or_empty_sections" in caplog.text
    assert "keys=['chapters', 'title']" in caplog.text


def test_deterministic_merge_and_llm_merge_fallback(client, monkeypatch):
    from backend.services.document_understanding_service import _merge_outlines_deterministically

    part1 = {
        "title": "ML_Unit_IV_V_Exam_Notes",
        "subject": "Machine Learning",
        "chapters": [
            {
                "order_index": 1,
                "title": "UNIT IV – ENSEMBLE LEARNING",
                "unit_title": "",
                "summary": "Combining models",
                "page_range": "1-4",
                "topics": [
                    {
                        "order_index": 1,
                        "title": "Ensemble Learning",
                        "subtopics": ["Bagging"],
                        "important_concepts": ["variance reduction"],
                        "prerequisites": [],
                        "difficulty": "medium",
                        "inferred": False,
                    }
                ],
                "inferred": False,
            }
        ],
        "important_concepts": ["Bagging"],
        "prerequisites": ["Decision Trees"],
        "suggested_learning_sequence": ["Ensemble Learning"],
        "uncertain_or_inferred": [],
    }
    part2 = {
        "title": "ML_Unit_IV_V_Exam_Notes",
        "subject": "Machine Learning",
        "chapters": [
            {
                "order_index": 1,
                "title": "UNIT IV – ENSEMBLE LEARNING",
                "unit_title": "",
                "summary": "",
                "page_range": "5-8",
                "topics": [
                    {
                        "order_index": 1,
                        "title": "Ensemble Learning",
                        "subtopics": ["Boosting", "Random Forests"],
                        "important_concepts": ["bias reduction"],
                        "prerequisites": [],
                        "difficulty": "medium",
                        "inferred": False,
                    }
                ],
                "inferred": False,
            },
            {
                "order_index": 2,
                "title": "UNIT V – REINFORCEMENT LEARNING",
                "unit_title": "",
                "summary": "Agents and rewards",
                "page_range": "12-16",
                "topics": [
                    {
                        "order_index": 1,
                        "title": "SARSA and Q-Learning",
                        "subtopics": [],
                        "important_concepts": ["TD learning"],
                        "prerequisites": ["Markov Decision Processes"],
                        "difficulty": "hard",
                        "inferred": False,
                    }
                ],
                "inferred": False,
            },
        ],
        "important_concepts": ["Q-Learning"],
        "prerequisites": [],
        "suggested_learning_sequence": ["SARSA and Q-Learning"],
        "uncertain_or_inferred": [],
    }

    merged = _merge_outlines_deterministically([part1, part2], "Fallback")
    assert len(merged["chapters"]) == 2
    assert merged["chapters"][0]["topics"][0]["subtopics"] == ["Bagging", "Boosting", "Random Forests"]
    assert merged["chapters"][1]["title"] == "UNIT V – REINFORCEMENT LEARNING"


def test_partial_chunk_failure_keeps_valid_chunks_and_completes(app, client, monkeypatch):
    _register(client, "partial_user", "partial@example.com")
    # Create 2 distinct chunks (~5000 chars each, combined > 7500 chars)
    page1 = "UNIT IV Ensemble Learning Bagging Boosting Random Forests Clustering K-Means. " * 65
    page2 = "UNIT V Reinforcement Learning Markov Decision Processes SARSA Q-Learning Perceptron. " * 65
    pdf_bytes = _build_pdf_bytes([page1, page2])
    up = client.post(
        "/api/materials/upload",
        data={"file": (io.BytesIO(pdf_bytes), "ML_Unit_IV_V_Exam_Notes.pdf", "application/pdf")},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    mat_id = up.get_json()["material"]["id"]

    valid_chunk_2 = {
        "title": "ML Unit IV & V Exam Notes",
        "subject": "Machine Learning",
        "units": [
            {
                "title": "UNIT V – REINFORCEMENT LEARNING AND NEURAL NETWORKS",
                "topics": [
                    {"title": "Reinforcement Learning", "subtopics": ["Markov Decision Processes"]},
                    {"title": "SARSA and Q-Learning", "difficulty": "hard"},
                    {"title": "Neural Network Architectures", "subtopics": ["Biological Neuron", "Artificial Neuron", "Activation Functions", "Rosenblatt's Perceptron"]},
                ],
            }
        ],
    }

    mock_client = MagicMock()
    # Chunk 1 fails on _validate_structure (empty chapters); Chunk 2 succeeds!
    mock_client.chat.completions_v2.side_effect = [
        _fake_chat_with_finish(json.dumps({"title": "Notes", "chapters": []})),
        _fake_chat_with_finish(json.dumps(valid_chunk_2)),
    ]
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    resp = client.post(f"/api/materials/{mat_id}/process")
    assert resp.status_code == 200
    structure = resp.get_json()["structure"]
    assert structure["chunks_analyzed"] == 2
    assert structure["chunks_succeeded"] == 1
    assert len(structure["failed_chunks"]) == 1
    assert structure["chapters"][0]["title"] == "UNIT V – REINFORCEMENT LEARNING AND NEURAL NETWORKS"
    assert any("could not be fully structured" in note for note in structure["uncertain_or_inferred"])

    with app.app_context():
        mat = db.session.get(LearningMaterial, mat_id)
        assert mat.processing_status == "completed"


def test_ml_unit_iv_v_structure_persists_and_generates_roadmap(client, monkeypatch):
    _register(client, "ml_student", "ml_student@example.com")
    pdf_bytes = _build_pdf_bytes(
        [
            "UNIT IV ENSEMBLE LEARNING AND UNSUPERVISED LEARNING. Ensemble Learning, Bagging, Boosting, Random Forests, Unsupervised Learning, Clustering, K-Means Clustering.",
            "UNIT V REINFORCEMENT LEARNING AND NEURAL NETWORKS. Reinforcement Learning, Markov Decision Processes, SARSA and Q-Learning, Biological Neuron, Artificial Neuron, Activation Functions, Rosenblatt's Perceptron, Neural Network Architectures.",
        ]
    )
    up = client.post(
        "/api/materials/upload",
        data={"file": (io.BytesIO(pdf_bytes), "ML_Unit_IV_V_Exam_Notes.pdf", "application/pdf")},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    mat_id = up.get_json()["material"]["id"]

    ml_units_response = {
        "title": "ML Unit IV & V Exam Notes",
        "subject": "Machine Learning",
        "units": [
            {
                "title": "UNIT IV – ENSEMBLE LEARNING AND UNSUPERVISED LEARNING",
                "summary": "Ensemble methods and clustering algorithms.",
                "page_range": "1-1",
                "topics": [
                    {"title": "Ensemble Learning", "subtopics": ["Bagging", "Boosting", "Random Forests"]},
                    {"title": "Unsupervised Learning", "subtopics": ["Clustering", "K-Means Clustering"]},
                ],
            },
            {
                "title": "UNIT V – REINFORCEMENT LEARNING AND NEURAL NETWORKS",
                "summary": "RL fundamentals and neural network basics.",
                "page_range": "2-2",
                "topics": [
                    {"title": "Reinforcement Learning", "subtopics": ["Markov Decision Processes", "SARSA and Q-Learning"]},
                    {"title": "Neural Networks", "subtopics": ["Biological Neuron", "Artificial Neuron", "Activation Functions", "Rosenblatt's Perceptron", "Neural Network Architectures"]},
                ],
            },
        ],
    }
    roadmap_response = {
        "title": "ML Unit IV & V Exam Roadmap",
        "summary": "Focused study path across Unit IV and Unit V.",
        "modules": [
            {
                "title": "Unit IV: Ensemble & Unsupervised Learning",
                "description": "Master bagging, boosting, random forests, and k-means.",
                "objectives": ["Compare bagging vs boosting"],
                "estimated_minutes": 60,
                "difficulty": "medium",
                "topics": [
                    {"title": "Ensemble Learning", "difficulty": "medium", "estimated_minutes": 30},
                    {"title": "K-Means Clustering", "difficulty": "medium", "estimated_minutes": 30},
                ],
            },
            {
                "title": "Unit V: RL & Neural Networks",
                "description": "Master MDPs, Q-learning, perceptrons, and architectures.",
                "objectives": ["Differentiate SARSA and Q-Learning"],
                "estimated_minutes": 75,
                "difficulty": "hard",
                "topics": [
                    {"title": "SARSA and Q-Learning", "difficulty": "hard", "estimated_minutes": 40},
                    {"title": "Rosenblatt's Perceptron", "difficulty": "medium", "estimated_minutes": 35},
                ],
            },
        ],
    }

    mock_client = MagicMock()
    mock_client.chat.completions_v2.side_effect = [
        _fake_chat_with_finish(json.dumps(ml_units_response)),
        _fake_chat_with_finish(json.dumps(roadmap_response)),
    ]
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    proc = client.post(f"/api/materials/{mat_id}/process")
    assert proc.status_code == 200
    assert len(proc.get_json()["structure"]["chapters"]) == 2

    rm = client.post(
        f"/api/materials/{mat_id}/roadmap",
        json={
            "learning_goal": "Prepare for Unit IV and V exams",
            "available_time": "2 days",
            "current_knowledge": "Intermediate",
        },
    )
    assert rm.status_code == 201
    assert len(rm.get_json()["roadmap"]["modules"]) == 2


# ---------------------------------------------------------------------------
# Regression tests: roadmap generation, fallback, idempotency & progress
# ---------------------------------------------------------------------------

def _real_ml_normalized_structure() -> dict:
    """Matches the actual persisted normalized schema for ML_Unit_IV_V_Exam_Notes.pdf."""
    return {
        "title": "ML_Unit_IV_V_Exam_Notes",
        "subject": "Machine Learning",
        "chapters": [
            {
                "order_index": 1,
                "title": "UNIT IV – ENSEMBLE LEARNING AND UNSUPERVISED LEARNING",
                "summary": "Combining models and clustering.",
                "page_range": "1-4",
                "inferred": False,
                "topics": [
                    {
                        "order_index": 1,
                        "title": "Ensemble Learning",
                        "subtopics": ["Bagging", "Boosting", "Random Forests"],
                        "important_concepts": ["variance reduction", "bias reduction"],
                        "prerequisites": ["Decision Trees"],
                        "difficulty": "medium",
                        "inferred": False,
                    },
                    {
                        "order_index": 2,
                        "title": "Unsupervised Learning",
                        "subtopics": ["Clustering", "K-Means Clustering"],
                        "important_concepts": ["unlabeled data"],
                        "prerequisites": [],
                        "difficulty": "easy",
                        "inferred": False,
                    },
                ],
            },
            {
                "order_index": 2,
                "title": "UNIT V – REINFORCEMENT LEARNING AND NEURAL NETWORKS",
                "summary": "RL and neural network foundations.",
                "page_range": "12-22",
                "inferred": False,
                "topics": [
                    {
                        "order_index": 1,
                        "title": "Markov Decision Processes (MDP)",
                        "subtopics": ["States", "Actions", "Rewards"],
                        "important_concepts": ["Bellman equation"],
                        "prerequisites": ["Probability"],
                        "difficulty": "hard",
                        "inferred": False,
                    },
                    {
                        "order_index": 2,
                        "title": "Neural Network Architectures",
                        "subtopics": ["Perceptron", "Activation Functions"],
                        "important_concepts": [],
                        "prerequisites": [],
                        "difficulty": "medium",
                        "inferred": False,
                    },
                ],
            },
        ],
        "important_concepts": ["Bagging", "Boosting", "MDP"],
        "prerequisites": ["Python basics"],
        "suggested_learning_sequence": [
            "Unsupervised Learning",
            "Ensemble Learning",
            "Markov Decision Processes (MDP)",
            "Neural Network Architectures",
        ],
        "uncertain_or_inferred": [],
    }


def test_roadmap_fallback_converts_real_structure_and_updates_progress(app, client, monkeypatch):
    """When Sarvam returns empty modules, roadmap deterministically preserves real units/topics."""
    from backend.models.learning import LearningModule, LearningRoadmap, LearningTopic

    _register(client, "rm_fallback", "rm_fallback@example.com")
    mat_id = _upload_sample_pdf(client, filename="ML_Unit_IV_V_Exam_Notes.pdf").get_json()["material"]["id"]
    with app.app_context():
        mat = db.session.get(LearningMaterial, mat_id)
        mat.subject = "Machine Learning"
        mat.structure_json = json.dumps(_real_ml_normalized_structure())
        mat.processing_status = "completed"
        db.session.commit()

    # Sarvam returns empty modules list -> deterministic structure-grounded fallback triggers
    mock_client = MagicMock()
    mock_client.chat.completions_v2.return_value = _fake_chat_with_finish(
        json.dumps({"title": "Roadmap", "modules": []})
    )
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    resp = client.post(
        f"/api/materials/{mat_id}/roadmap",
        json={
            "learning_goal": "Pass ML Unit IV & V exams",
            "available_time": "2 days",
            "current_knowledge": "Beginner",
        },
    )
    assert resp.status_code == 201
    roadmap = resp.get_json()["roadmap"]
    assert roadmap["subject"] == "Machine Learning"
    assert len(roadmap["modules"]) == 2
    assert roadmap["modules"][0]["title"] == "UNIT IV – ENSEMBLE LEARNING AND UNSUPERVISED LEARNING"
    # Learning sequence respected: Unsupervised Learning ordered before Ensemble Learning
    assert [t["title"] for t in roadmap["modules"][0]["topics"]] == [
        "Unsupervised Learning",
        "Ensemble Learning",
    ]
    assert "Bagging" in roadmap["modules"][0]["topics"][1]["key_concepts"]
    assert "Subtopics: Bagging, Boosting, Random Forests" in roadmap["modules"][0]["topics"][1]["description"]
    assert "Decision Trees" in roadmap["modules"][0]["prerequisites"]

    # Database relationships & live /api/progress verified
    with app.app_context():
        assert db.session.query(LearningRoadmap).count() == 1
        assert db.session.query(LearningModule).count() == 2
        assert db.session.query(LearningTopic).count() == 4

    prog = client.get("/api/progress").get_json()["progress"]
    assert prog["total_documents"] == 1
    assert prog["total_modules"] == 2
    assert prog["total_topics"] == 4
    assert prog["completed_topics"] == 0


def test_roadmap_accepts_alternative_keys_and_handles_missing_optional_fields():
    from backend.services.learning_service import _validate_roadmap_payload

    raw = {
        "roadmap": {
            "name": "ML Study Plan",
            "learning_modules": [
                {
                    "heading": "UNIT IV – Ensemble Learning",
                    "topics": ["Bagging", "Boosting"],
                }
            ],
        }
    }
    plan = _validate_roadmap_payload(raw, "Fallback", fallback_subject="Machine Learning")
    assert plan["title"] == "ML Study Plan"
    assert plan["subject"] == "Machine Learning"
    assert len(plan["modules"]) == 1
    assert plan["modules"][0]["difficulty"] == "medium"
    assert plan["modules"][0]["prerequisites"] == []
    assert [t["title"] for t in plan["modules"][0]["topics"]] == ["Bagging", "Boosting"]


def test_roadmap_generation_is_idempotent_and_handles_retry_after_failure(app, client, monkeypatch):
    from backend.models.learning import LearningModule, LearningRoadmap, LearningTopic
    from sarvamai.errors import TooManyRequestsError

    _register(client, "rm_idem", "rm_idem@example.com")
    mat_id = _upload_sample_pdf(client).get_json()["material"]["id"]
    with app.app_context():
        mat = db.session.get(LearningMaterial, mat_id)
        mat.subject = "Machine Learning"
        mat.structure_json = json.dumps(_real_ml_normalized_structure())
        mat.processing_status = "completed"
        db.session.commit()

    # 1. Transient rate-limit error fails cleanly without persisting partial rows
    mock_client = MagicMock()
    mock_client.chat.completions_v2.side_effect = TooManyRequestsError(body="rate limit")
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    fail_resp = client.post(
        f"/api/materials/{mat_id}/roadmap",
        json={
            "learning_goal": "Exam prep",
            "available_time": "2 days",
            "current_knowledge": "Intermediate",
        },
    )
    assert fail_resp.status_code == 429
    with app.app_context():
        assert db.session.query(LearningRoadmap).count() == 0

    # 2. Retry succeeds
    mock_client.chat.completions_v2.side_effect = None
    mock_client.chat.completions_v2.return_value = _fake_chat_with_finish(
        json.dumps(SAMPLE_ROADMAP_JSON)
    )
    first_ok = client.post(
        f"/api/materials/{mat_id}/roadmap",
        json={
            "learning_goal": "Exam prep",
            "available_time": "2 days",
            "current_knowledge": "Intermediate",
        },
    )
    assert first_ok.status_code == 201
    calls_after_first = mock_client.chat.completions_v2.call_count

    # 3. Repeated identical request is idempotent (no duplicate rows, no extra LLM call)
    second_ok = client.post(
        f"/api/materials/{mat_id}/roadmap",
        json={
            "learning_goal": "Exam prep",
            "available_time": "2 days",
            "current_knowledge": "Intermediate",
        },
    )
    assert second_ok.status_code == 201
    assert second_ok.get_json()["roadmap"]["id"] == first_ok.get_json()["roadmap"]["id"]
    assert mock_client.chat.completions_v2.call_count == calls_after_first

    with app.app_context():
        assert db.session.query(LearningRoadmap).count() == 1
        assert db.session.query(LearningModule).count() == 1
        assert db.session.query(LearningTopic).count() == 2


# ---------------------------------------------------------------------------
# Regression tests: answer evaluation contract, retries, aliases & safety
# ---------------------------------------------------------------------------

def test_evaluate_answer_handles_aliases_lists_dicts_and_markdown_fences(configured_app_eval, monkeypatch):
    from backend.services.llm_service import evaluate_answer

    mock_client = MagicMock()
    # 1. Markdown-fenced JSON using alternative field names and list concept_coverage
    fenced_alt = (
        "Here is the evaluation:\n```json\n"
        + json.dumps(
            {
                "correctness_score": 85,
                "correctness": "Solid conceptual grasp.",
                "concept_coverage_score": 80,
                "covered_concepts": ["Bagging", "Variance reduction"],
                "missed_concepts": ["Random feature subsets"],
                "technical_accuracy_score": 85,
                "accuracy": "Accurate explanation.",
                "clarity_score": 90,
                "clarity_summary": "Easy to follow.",
                "strengths": ["Clear distinction between models"],
                "improvements": ["Mention feature sampling per split."],
                "feedback": "Good job! Review feature subsampling next.",
                "overall_score": 84,
            }
        )
        + "\n```"
    )
    mock_client.chat.completions_v2.return_value = _fake_chat_with_finish(fenced_alt)
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    with configured_app_eval.app_context():
        result = evaluate_answer(
            question="How does bagging reduce overfitting?",
            expected_concepts=["Bagging", "Variance reduction", "Random feature subsets"],
            student_answer="Bagging lo multiple models train chesi variance thaggistham.",
            language="te-en",
            topic_title="Ensemble Learning",
            topic_subtopics=["Bagging", "Boosting", "Random Forests"],
        )
    assert "Bagging" in result["concept_coverage"]
    assert result["missing_concepts"] == ["Random feature subsets"]
    assert result["strengths"] == ["Clear distinction between models"]
    assert result["improvements"] == ["Mention feature sampling per split."]
    assert result["score"] == result["overall_score"] == 84
    assert result["correctness"] == "Solid conceptual grasp."
    assert result["feedback"].startswith("Good job!")

    sent_prompt = mock_client.chat.completions_v2.call_args.kwargs["messages"]
    assert "Ensemble Learning" in sent_prompt[1]["content"]
    assert "dropping technical keywords" in sent_prompt[0]["content"]


@pytest.fixture()
def configured_app_eval(app):
    return app


def test_evaluate_missing_concept_coverage_retries_once_and_recovers(app, monkeypatch):
    from backend.services.llm_service import evaluate_answer

    missing_cc = {
        "correctness_score": 80,
        "concept_coverage_score": 70,
        "missing_concepts": ["loss function"],
        "technical_accuracy_score": 80,
        "technical_accuracy": "Mostly accurate.",
        "clarity_score": 80,
        "clarity": "Clear.",
        "improvement_suggestions": ["Explain loss function."],
        "overall_score": 77,
    }
    complete_cc = {
        **missing_cc,
        "concept_coverage": "Covered labeled data clearly; omitted loss function.",
    }
    mock_client = MagicMock()
    mock_client.chat.completions_v2.side_effect = [
        _fake_chat_with_finish(json.dumps(missing_cc)),
        _fake_chat_with_finish(json.dumps(complete_cc)),
    ]
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    with app.app_context():
        result = evaluate_answer(
            "What is supervised learning?",
            ["labeled data", "loss function"],
            "Supervised learning lo labeled data untundi.",
            language="te-en",
        )
    assert mock_client.chat.completions_v2.call_count == 2
    assert "labeled data" in result["concept_coverage"]


def test_evaluate_failure_does_not_complete_topic_and_duplicate_is_idempotent(app, client, monkeypatch):
    from backend.models.learning import AssessmentResult, LearningTopic

    _register(client, "eval_guard", "eval_guard@example.com")
    _mat_id, roadmap, mock_client = _setup_full_roadmap(client, monkeypatch)
    topic_id = roadmap["modules"][0]["topics"][0]["id"]

    # 1. Generate a question
    mock_client.chat.completions_v2.side_effect = None
    mock_client.chat.completions_v2.return_value = _fake_chat_with_finish(
        json.dumps(
            {
                "questions": [
                    {
                        "question": "Explain supervised learning.",
                        "expected_concepts": ["labeled data"],
                        "difficulty": "easy",
                        "reference_points": ["Uses labeled pairs."],
                    }
                ]
            }
        )
    )
    q_resp = client.post(f"/api/learning/topics/{topic_id}/questions", json={"count": 1})
    assert q_resp.status_code == 201
    assessment_id = q_resp.get_json()["assessment"]["id"]

    # 2. Failed evaluation (concept_coverage missing on both initial & retry) must NOT complete topic
    bad_eval = {
        "correctness_score": 80,
        "concept_coverage_score": 80,
        "missing_concepts": [],
        "technical_accuracy_score": 80,
        "technical_accuracy": "Good.",
        "clarity_score": 80,
        "clarity": "Clear.",
        "improvement_suggestions": ["Add example."],
        "overall_score": 80,
    }
    mock_client.chat.completions_v2.side_effect = [
        _fake_chat_with_finish(json.dumps(bad_eval)),
        _fake_chat_with_finish(json.dumps(bad_eval)),
    ]
    fail_eval = client.post(
        f"/api/learning/topics/{topic_id}/evaluate",
        json={
            "assessment_id": assessment_id,
            "question_index": 0,
            "student_answer": "Labeled data helps train the model.",
            "language": "en-IN",
        },
    )
    assert fail_eval.status_code == 502
    with app.app_context():
        assert db.session.get(LearningTopic, topic_id).status != "completed"
        assert db.session.query(AssessmentResult).count() == 0

    # 3. Retry with valid response succeeds & saves result
    good_eval = {
        **bad_eval,
        "concept_coverage": "Accurately explained labeled data.",
        "feedback": "Great start!",
    }
    mock_client.chat.completions_v2.side_effect = [
        _fake_chat_with_finish(json.dumps(good_eval)),
        _fake_chat_with_finish("Great start explaining labeled data!"),
    ]
    ok_eval = client.post(
        f"/api/learning/topics/{topic_id}/evaluate",
        json={
            "assessment_id": assessment_id,
            "question_index": 0,
            "student_answer": "Labeled data helps train the model.",
            "language": "en-IN",
        },
    )
    assert ok_eval.status_code == 201
    saved_id = ok_eval.get_json()["result"]["id"]
    calls_before_dup = mock_client.chat.completions_v2.call_count

    # 4. Submitting exact same answer again returns existing result without duplicate row
    dup_eval = client.post(
        f"/api/learning/topics/{topic_id}/evaluate",
        json={
            "assessment_id": assessment_id,
            "question_index": 0,
            "student_answer": "Labeled data helps train the model.",
            "language": "en-IN",
        },
    )
    assert dup_eval.status_code == 201
    assert dup_eval.get_json()["result"]["id"] == saved_id
    assert mock_client.chat.completions_v2.call_count == calls_before_dup
    with app.app_context():
        assert db.session.query(AssessmentResult).count() == 1
        assert db.session.get(LearningTopic, topic_id).status == "in_progress"
