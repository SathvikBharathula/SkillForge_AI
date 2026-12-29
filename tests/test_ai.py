"""Phase 2 tests for Sarvam AI service layer and authenticated /api/ai/* routes.

All external Sarvam SDK calls are mocked; no real API credits are consumed.
"""

from __future__ import annotations

import base64
import io
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from sarvamai.errors import TooManyRequestsError, UnauthorizedError

from backend import create_app
from backend.extensions import db
from backend.services.llm_service import (
    evaluate_answer,
    generate_explanation,
    generate_feedback,
    generate_questions,
)
from backend.services.sarvam_client import sanitize_error_text
from backend.services.tts_service import MAX_TTS_TEXT_LENGTH, VALID_V4_SPEAKERS


def _fake_chat_response(content: str) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


@pytest.fixture()
def app():
    """Create an isolated testing Flask app with no Sarvam key by default."""
    application = create_app("testing")
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def configured_app(app):
    """Enable a fake Sarvam API key and valid Bulbul v4 Flash speaker for mocked tests."""
    app.config["SARVAM_API_KEY"] = "sk_fake_test_secret_value_12345"
    app.config["SARVAM_TTS_SPEAKER"] = "kavitha_te_conversation"
    return app


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def auth_client(configured_app):
    """Authenticated test client with fake Sarvam configuration active."""
    test_client = configured_app.test_client()
    resp = test_client.post(
        "/api/register",
        json={
            "username": "ai_tester",
            "email": "ai_tester@example.com",
            "password": "Password123!",
        },
    )
    assert resp.status_code == 201
    return test_client


def _login_unconfigured(client):
    resp = client.post(
        "/api/register",
        json={
            "username": "no_key_user",
            "email": "nokey@example.com",
            "password": "Password123!",
        },
    )
    assert resp.status_code == 201
    return client


# ---------------------------------------------------------------------------
# Authentication & AI status
# ---------------------------------------------------------------------------

def test_ai_routes_require_authentication(client):
    """Every /api/ai/* endpoint rejects unauthenticated requests with HTTP 401."""
    assert client.get("/api/ai/status").status_code == 401
    assert client.post("/api/ai/explain", json={"topic": "Indexes"}).status_code == 401
    assert client.post("/api/ai/questions", json={"topic": "Indexes"}).status_code == 401
    assert client.post("/api/ai/evaluate", json={}).status_code == 401
    assert client.post("/api/ai/transcribe").status_code == 401
    assert client.post("/api/ai/speak", json={}).status_code == 401


def test_ai_status_without_api_key(client):
    """AI status reports configured=False and never leaks key fields."""
    _login_unconfigured(client)
    response = client.get("/api/ai/status")
    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == "success"
    assert body["ai"]["configured"] is False
    assert body["ai"]["models"] == {
        "chat": "sarvam-105b",
        "stt": "saaras:v4",
        "tts": "bulbul:v4-flash",
    }
    assert "api_key" not in body["ai"]


def test_ai_status_with_api_key_never_exposes_secret(auth_client, configured_app):
    """AI status reports configured=True without returning the API key anywhere."""
    response = auth_client.get("/api/ai/status")
    assert response.status_code == 200
    raw_text = response.get_data(as_text=True)
    assert configured_app.config["SARVAM_API_KEY"] not in raw_text
    body = response.get_json()
    assert body["ai"]["configured"] is True
    assert body["ai"]["tts_speaker_configured"] is True


def test_ai_status_reads_live_app_config_not_separate_env_lookup(client, app, monkeypatch):
    """Regression test: /api/ai/status and client read strictly from current_app.config."""
    _login_unconfigured(client)

    # Even if os.environ has a key, an empty app.config['SARVAM_API_KEY'] must report False and return 503.
    monkeypatch.setenv("SARVAM_API_KEY", "sk_env_should_not_override_app_config")
    app.config["SARVAM_API_KEY"] = ""
    status_missing = client.get("/api/ai/status")
    assert status_missing.status_code == 200
    assert status_missing.get_json()["ai"]["configured"] is False
    assert client.post("/api/ai/explain", json={"topic": "Indexes"}).status_code == 503

    # Setting app.config['SARVAM_API_KEY'] immediately flips status to True without exposing the key.
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    fake_app_key = "sk_app_config_only_key_98765"
    app.config["SARVAM_API_KEY"] = fake_app_key
    status_present = client.get("/api/ai/status")
    assert status_present.status_code == 200
    assert status_present.get_json()["ai"]["configured"] is True
    assert fake_app_key not in status_present.get_data(as_text=True)

    # Clear key again and confirm client initialization also sees app.config immediately.
    app.config["SARVAM_API_KEY"] = "   "
    assert client.get("/api/ai/status").get_json()["ai"]["configured"] is False
    assert client.post("/api/ai/explain", json={"topic": "Indexes"}).status_code == 503


def test_missing_api_key_returns_safe_503(client):
    """AI generation endpoints return 503 safely when SARVAM_API_KEY is unset."""
    _login_unconfigured(client)

    explain = client.post("/api/ai/explain", json={"topic": "Caching"})
    assert explain.status_code == 503
    assert explain.get_json()["code"] == "sarvam_not_configured"

    questions = client.post("/api/ai/questions", json={"topic": "Caching", "count": 2})
    assert questions.status_code == 503

    evaluate = client.post(
        "/api/ai/evaluate",
        json={
            "question": "What is caching?",
            "expected_concepts": ["latency"],
            "student_answer": "Caching stores hot data for fast reads.",
        },
    )
    assert evaluate.status_code == 503

    audio_data = {"audio": (io.BytesIO(b"RIFFfakewav"), "clip.wav", "audio/wav")}
    transcribe = client.post(
        "/api/ai/transcribe",
        data=audio_data,
        content_type="multipart/form-data",
    )
    assert transcribe.status_code == 503

    speak = client.post(
        "/api/ai/speak",
        json={
            "text": "Hello learner",
            "language_code": "en-IN",
            "speaker": "kavitha_te_conversation",
        },
    )
    assert speak.status_code == 503


# ---------------------------------------------------------------------------
# Explanation, Questions, Evaluation & Feedback (mocked V2 chat completions)
# ---------------------------------------------------------------------------

def test_explain_endpoint_with_mocked_response(auth_client, monkeypatch):
    """POST /api/ai/explain validates and returns structured explanation fields."""
    mock_client = MagicMock()
    mock_client.chat.completions_v2.return_value = _fake_chat_response(
        json.dumps(
            {
                "simple_explanation": "An index is like a book's table of contents.",
                "technical_explanation": "Indexes use B-tree or hash structures to avoid full table scans.",
                "practical_example": "CREATE INDEX idx_users_email ON users(email);",
                "important_concepts": ["B-tree", "Lookup speed", "Write overhead"],
                "short_recap": "Indexes speed up reads at the cost of extra storage and slower writes.",
            }
        )
    )
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    response = auth_client.post(
        "/api/ai/explain",
        json={"topic": "Database Indexing", "language": "te-en", "context": "SQLite basics"},
    )
    assert response.status_code == 200
    exp = response.get_json()["explanation"]
    assert exp["topic"] == "Database Indexing"
    assert exp["language"] == "te-en"
    assert len(exp["important_concepts"]) == 3

    call_kwargs = mock_client.chat.completions_v2.call_args.kwargs
    assert call_kwargs["model"] == "sarvam-105b"
    assert call_kwargs["response_format"] == {"type": "json_object"}


def test_questions_endpoint_with_mocked_response_and_validation(auth_client, monkeypatch):
    """POST /api/ai/questions returns structured questions and validates bounds."""
    mock_client = MagicMock()
    mock_client.chat.completions_v2.return_value = _fake_chat_response(
        json.dumps(
            {
                "questions": [
                    {
                        "question": "What makes a REST API idempotent?",
                        "expected_concepts": ["HTTP methods", "PUT vs POST", "Side effects"],
                        "difficulty": "medium",
                        "reference_points": ["Repeating PUT yields same state"],
                    },
                    {
                        "question": "When should you use HTTP 409 vs 400?",
                        "expected_concepts": ["Conflict", "Validation error"],
                        "difficulty": "medium",
                        "reference_points": ["409 for duplicate state, 400 for malformed input"],
                    },
                ]
            }
        )
    )
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    bad_count = auth_client.post("/api/ai/questions", json={"topic": "REST", "count": 99})
    assert bad_count.status_code == 400

    bad_diff = auth_client.post("/api/ai/questions", json={"topic": "REST", "difficulty": "impossible"})
    assert bad_diff.status_code == 400

    response = auth_client.post(
        "/api/ai/questions",
        json={"topic": "REST APIs", "difficulty": "medium", "count": 2},
    )
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["count"] == 2
    assert len(data["questions"]) == 2
    assert data["questions"][0]["expected_concepts"] == ["HTTP methods", "PUT vs POST", "Side effects"]


def test_evaluate_telugu_english_codemix_and_transparent_score(auth_client, monkeypatch):
    """POST /api/ai/evaluate accepts Tenglish answers and computes overall_score transparently."""
    mock_client = MagicMock()
    mock_client.chat.completions_v2.return_value = _fake_chat_response(
        json.dumps(
            {
                "correctness_score": 90,
                "concept_coverage_score": 80,
                "concept_coverage": "Covered fast lookups and write overhead accurately.",
                "missing_concepts": ["B-tree structure"],
                "technical_accuracy_score": 85,
                "technical_accuracy": "Accurate explanation of read/write trade-offs.",
                "clarity_score": 90,
                "clarity": "Clear Telugu-English explanation.",
                "improvement_suggestions": ["Mention how B-trees keep keys sorted."],
                # Intentionally bogus model total to verify server-side weighted computation:
                "overall_score": 12,
            }
        )
    )
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    response = auth_client.post(
        "/api/ai/evaluate",
        json={
            "question": "Why do we use database indexes?",
            "expected_concepts": ["fast lookups", "B-tree", "write overhead"],
            "student_answer": "Index use chesthe full table scan lekunda fast ga data fetch avthundi, kaani writes koncham slow avthayi.",
            "language": "te-en",
        },
    )
    assert response.status_code == 200
    ev = response.get_json()["evaluation"]
    # 0.4*90 + 0.3*80 + 0.2*85 + 0.1*90 = 36 + 24 + 17 + 9 = 86
    assert ev["overall_score"] == 86
    assert ev["missing_concepts"] == ["B-tree structure"]

    sent_messages = mock_client.chat.completions_v2.call_args.kwargs["messages"]
    assert "Telugu-English code-mixed" in sent_messages[0]["content"]


def test_evaluate_with_include_feedback_and_service_helper(auth_client, monkeypatch):
    """evaluate endpoint optionally invokes generate_feedback when requested."""
    mock_client = MagicMock()
    eval_json = json.dumps(
        {
            "correctness_score": 80,
            "concept_coverage_score": 70,
            "concept_coverage": "Covered main idea.",
            "missing_concepts": [],
            "technical_accuracy_score": 80,
            "technical_accuracy": "Sound.",
            "clarity_score": 80,
            "clarity": "Clear.",
            "improvement_suggestions": ["Add a concrete example."],
            "overall_score": 77,
        }
    )
    mock_client.chat.completions_v2.side_effect = [
        _fake_chat_response(eval_json),
        _fake_chat_response("Great grasp of the core idea! Try adding a real SQL example next time."),
    ]
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    response = auth_client.post(
        "/api/ai/evaluate",
        json={
            "question": "Explain transactions.",
            "expected_concepts": ["atomicity"],
            "student_answer": "All queries succeed together or roll back together.",
            "include_feedback": True,
        },
    )
    assert response.status_code == 200
    body = response.get_json()
    assert body["evaluation"]["overall_score"] == 77
    assert "Great grasp" in body["feedback"]


def test_malformed_model_json_and_missing_fields_handled_safely(auth_client, monkeypatch):
    """Malformed JSON or incomplete schemas return 502 SarvamInvalidResponseError."""
    mock_client = MagicMock()
    mock_client.chat.completions_v2.return_value = _fake_chat_response("not valid json {{{")
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    malformed = auth_client.post("/api/ai/explain", json={"topic": "Concurrency"})
    assert malformed.status_code == 502
    assert malformed.get_json()["code"] == "sarvam_invalid_response"

    mock_client.chat.completions_v2.return_value = _fake_chat_response(
        json.dumps({"simple_explanation": "Only one field"})
    )
    incomplete = auth_client.post("/api/ai/explain", json={"topic": "Concurrency"})
    assert incomplete.status_code == 502
    assert incomplete.get_json()["code"] == "sarvam_invalid_response"

    mock_client.chat.completions_v2.return_value = SimpleNamespace(choices=[])
    empty_choices = auth_client.post("/api/ai/explain", json={"topic": "Concurrency"})
    assert empty_choices.status_code == 502


def test_invalid_payloads_rejected_on_llm_routes(auth_client):
    """Missing/invalid fields return HTTP 400 before contacting Sarvam."""
    assert auth_client.post("/api/ai/explain", json={}).status_code == 400
    assert auth_client.post("/api/ai/explain", data="topic=hi").status_code == 400
    assert auth_client.post("/api/ai/questions", json={"topic": ""}).status_code == 400
    assert (
        auth_client.post(
            "/api/ai/evaluate",
            json={"question": "Q", "expected_concepts": [], "student_answer": "A"},
        ).status_code
        == 400
    )


# ---------------------------------------------------------------------------
# API error handling, rate limits, timeouts & secret scrubbing
# ---------------------------------------------------------------------------

def test_rate_limit_auth_and_timeout_errors_mapped_safely(auth_client, configured_app, monkeypatch):
    """Rate limits, auth failures, and timeouts return safe HTTP codes with zero secret leakage."""
    mock_client = MagicMock()
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    mock_client.chat.completions_v2.side_effect = TooManyRequestsError(body="rate limit")
    rl_resp = auth_client.post("/api/ai/explain", json={"topic": "Caching"})
    assert rl_resp.status_code == 429
    assert rl_resp.get_json()["code"] == "sarvam_rate_limited"

    secret = configured_app.config["SARVAM_API_KEY"]
    mock_client.chat.completions_v2.side_effect = UnauthorizedError(body=f"bad key {secret}")
    auth_resp = auth_client.post("/api/ai/explain", json={"topic": "Caching"})
    assert auth_resp.status_code == 502
    assert auth_resp.get_json()["code"] == "sarvam_auth_error"
    assert secret not in auth_resp.get_data(as_text=True)

    mock_client.chat.completions_v2.side_effect = httpx.TimeoutException("timed out")
    timeout_resp = auth_client.post("/api/ai/explain", json={"topic": "Caching"})
    assert timeout_resp.status_code == 504
    assert timeout_resp.get_json()["code"] == "sarvam_network_error"


def test_sanitize_error_text_redacts_secret():
    """sanitize_error_text removes any occurrence of the configured API key."""
    assert "[REDACTED]" in sanitize_error_text("failed for key abc123", "abc123")
    assert "abc123" not in sanitize_error_text("failed for key abc123", "abc123")


# ---------------------------------------------------------------------------
# Speech-to-text (Saaras v4) validation & mocked transcription
# ---------------------------------------------------------------------------

def test_transcribe_validation_rejects_bad_uploads(auth_client, configured_app):
    """Invalid audio uploads are rejected with HTTP 400."""
    assert auth_client.post("/api/ai/transcribe").status_code == 400

    bad_ext = auth_client.post(
        "/api/ai/transcribe",
        data={"audio": (io.BytesIO(b"pdfdata"), "notes.pdf", "application/pdf")},
        content_type="multipart/form-data",
    )
    assert bad_ext.status_code == 400

    bad_mime = auth_client.post(
        "/api/ai/transcribe",
        data={"audio": (io.BytesIO(b"text"), "clip.wav", "text/plain")},
        content_type="multipart/form-data",
    )
    assert bad_mime.status_code == 400

    empty_file = auth_client.post(
        "/api/ai/transcribe",
        data={"audio": (io.BytesIO(b""), "clip.wav", "audio/wav")},
        content_type="multipart/form-data",
    )
    assert empty_file.status_code == 400

    configured_app.config["MAX_AUDIO_FILE_SIZE"] = 10
    too_large = auth_client.post(
        "/api/ai/transcribe",
        data={"audio": (io.BytesIO(b"x" * 25), "clip.wav", "audio/wav")},
        content_type="multipart/form-data",
    )
    assert too_large.status_code == 400

    configured_app.config["MAX_AUDIO_FILE_SIZE"] = 10 * 1024 * 1024
    bad_lang = auth_client.post(
        "/api/ai/transcribe",
        data={
            "audio": (io.BytesIO(b"RIFFwave"), "clip.wav", "audio/wav"),
            "language_code": "xx-ZZ",
        },
        content_type="multipart/form-data",
    )
    assert bad_lang.status_code == 400


def test_transcribe_success_with_mocked_saaras_v4(auth_client, monkeypatch):
    """Valid audio upload calls saaras:v4 with codemix mode and returns clean transcript."""
    mock_client = MagicMock()
    mock_client.speech_to_text.transcribe.return_value = SimpleNamespace(
        request_id="req_stt_1",
        transcript="Index use chesthe query fast ga execute avthundi.",
        language_code="te-IN",
        language_probability=0.92,
    )
    monkeypatch.setattr("backend.services.speech_service.get_sarvam_client", lambda: mock_client)

    response = auth_client.post(
        "/api/ai/transcribe",
        data={"audio": (io.BytesIO(b"RIFFmockwavbytes"), "answer.wav", "audio/wav")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 200
    t = response.get_json()["transcription"]
    assert t["model"] == "saaras:v4"
    assert t["mode"] == "codemix"
    assert t["language_code"] == "te-IN"
    assert "fast ga" in t["transcript"]

    call_kwargs = mock_client.speech_to_text.transcribe.call_args.kwargs
    assert call_kwargs["model"] == "saaras:v4"
    assert call_kwargs["mode"] == "codemix"
    assert call_kwargs["language_code"] == "unknown"


# ---------------------------------------------------------------------------
# Text-to-speech (Bulbul v4 Flash) validation & mocked audio response
# ---------------------------------------------------------------------------

def test_tts_input_validation_and_speaker_enforcement(auth_client, configured_app):
    """TTS rejects empty text, oversized text, invalid languages, and invalid/v3 speakers."""
    assert auth_client.post("/api/ai/speak", json={"text": "", "language_code": "en-IN"}).status_code == 400
    assert (
        auth_client.post(
            "/api/ai/speak",
            json={"text": "a" * (MAX_TTS_TEXT_LENGTH + 1), "language_code": "en-IN"},
        ).status_code
        == 400
    )
    assert auth_client.post("/api/ai/speak", json={"text": "Hello", "language_code": "xx-ZZ"}).status_code == 400
    assert (
        auth_client.post(
            "/api/ai/speak",
            json={"text": "Hello", "language_code": "en-IN", "speaker": "not_a_real_speaker"},
        ).status_code
        == 400
    )
    # Legacy Bulbul v3 flat speaker name must be rejected on bulbul:v4-flash.
    assert (
        auth_client.post(
            "/api/ai/speak",
            json={"text": "Hello", "language_code": "en-IN", "speaker": "anushka"},
        ).status_code
        == 400
    )
    # Missing default speaker when request omits speaker returns 400.
    configured_app.config["SARVAM_TTS_SPEAKER"] = ""
    assert (
        auth_client.post(
            "/api/ai/speak",
            json={"text": "Hello", "language_code": "en-IN"},
        ).status_code
        == 400
    )


def test_tts_success_returns_playable_audio_and_rejects_bad_base64(auth_client, monkeypatch):
    """Valid TTS request returns decoded audio bytes with proper Content-Type."""
    assert "kavitha_te_conversation" in VALID_V4_SPEAKERS

    fake_audio = b"RIFF\x24\x00\x00\x00WAVEfmt "
    mock_client = MagicMock()
    mock_client.text_to_speech.convert.return_value = SimpleNamespace(
        request_id="req_tts_1",
        audios=[base64.b64encode(fake_audio).decode("ascii")],
    )
    monkeypatch.setattr("backend.services.tts_service.get_sarvam_client", lambda: mock_client)

    response = auth_client.post(
        "/api/ai/speak",
        json={
            "text": "Namaskaram, SkillForge AI ki swagatham.",
            "language_code": "te-IN",
            "speaker": "kavitha_te_conversation",
        },
    )
    assert response.status_code == 200
    assert response.mimetype == "audio/wav"
    assert response.data == fake_audio
    assert response.headers.get("X-Sarvam-Model") == "bulbul:v4-flash"
    assert response.headers.get("X-Sarvam-Speaker") == "kavitha_te_conversation"

    mock_client.text_to_speech.convert.return_value = SimpleNamespace(
        request_id="req_tts_bad",
        audios=["%%%not-valid-base64%%%"],
    )
    bad_b64 = auth_client.post(
        "/api/ai/speak",
        json={
            "text": "Hello",
            "language_code": "en-IN",
            "speaker": "kavitha_te_conversation",
        },
    )
    assert bad_b64.status_code == 502
    assert bad_b64.get_json()["code"] == "sarvam_invalid_response"


def test_direct_service_helpers_with_mocked_client(configured_app, monkeypatch):
    """Direct unit smoke check for service helpers inside Flask app context."""
    mock_client = MagicMock()
    mock_client.chat.completions_v2.side_effect = [
        _fake_chat_response(
            json.dumps(
                {
                    "simple_explanation": "s",
                    "technical_explanation": "t",
                    "practical_example": "e",
                    "important_concepts": ["c1", "c2", "c3"],
                    "short_recap": "r",
                }
            )
        ),
        _fake_chat_response(
            json.dumps(
                {
                    "questions": [
                        {
                            "question": "Q1?",
                            "expected_concepts": ["a"],
                            "difficulty": "easy",
                            "reference_points": ["p"],
                        }
                    ]
                }
            )
        ),
        _fake_chat_response(
            json.dumps(
                {
                    "correctness_score": 100,
                    "concept_coverage_score": 100,
                    "concept_coverage": "All covered",
                    "missing_concepts": [],
                    "technical_accuracy_score": 100,
                    "technical_accuracy": "Accurate",
                    "clarity_score": 100,
                    "clarity": "Clear",
                    "improvement_suggestions": ["Keep going!"],
                    "overall_score": 100,
                }
            )
        ),
        _fake_chat_response("Excellent work covering every concept clearly."),
    ]
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    with configured_app.app_context():
        assert generate_explanation("Stacks")["topic"] == "Stacks"
        assert generate_questions("Stacks", difficulty="easy", count=1)["count"] == 1
        ev = evaluate_answer("What is LIFO?", ["last in first out"], "Last item added pops first.")
        assert ev["overall_score"] == 100
        assert "Excellent work" in generate_feedback(ev)
