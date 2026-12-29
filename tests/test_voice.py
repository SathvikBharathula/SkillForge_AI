"""Phase 4 tests for Voice Studio: STT, TTS, voice assessment, isolation & frontend safety.

All Sarvam SDK calls are mocked; no real API credits are consumed.
"""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sarvamai.errors import ServiceUnavailableError

from backend import create_app
from backend.extensions import db
from backend.models.learning import AssessmentResult
from backend.services.speech_service import SUPPORTED_STT_LANGUAGES
from backend.services.tts_service import (
    RECOMMENDED_V4_SPEAKERS,
    SUPPORTED_TTS_LANGUAGES,
    VALID_V4_SPEAKERS,
)


def _fake_chat_response(content: str) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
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
    application.config["SARVAM_API_KEY"] = "sk_fake_voice_phase4_key"
    application.config["SARVAM_TTS_SPEAKER"] = "kavitha_te_conversation"
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def _register(client, username="voice_learner", email="voice@example.com"):
    resp = client.post(
        "/api/register",
        json={"username": username, "email": email, "password": "Password123!"},
    )
    assert resp.status_code == 201


def _create_topic_with_question(client, monkeypatch):
    pdf_bytes = _build_pdf_bytes(
        "Supervised learning uses labeled dataset to train models and generate predictions."
    )
    up = client.post(
        "/api/materials/upload",
        data={"file": (io.BytesIO(pdf_bytes), "ml.pdf", "application/pdf"), "title": "ML Guide"},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    mat_id = up.get_json()["material"]["id"]

    structure = {
        "title": "ML Guide",
        "subject": "Machine Learning",
        "chapters": [
            {
                "title": "ML Basics",
                "summary": "Core ML definitions",
                "page_range": "1-1",
                "inferred": False,
                "topics": [
                    {
                        "title": "Supervised Learning",
                        "subtopics": [],
                        "important_concepts": ["labeled dataset", "training"],
                        "prerequisites": [],
                        "difficulty": "easy",
                        "inferred": False,
                    }
                ],
            }
        ],
        "important_concepts": ["labeled dataset"],
        "prerequisites": [],
        "suggested_learning_sequence": ["Supervised Learning"],
        "uncertain_or_inferred": [],
    }
    roadmap = {
        "title": "Voice Prep Roadmap",
        "summary": "Quick supervised learning prep",
        "modules": [
            {
                "title": "Module 1: Supervised Learning",
                "description": "Core paradigm",
                "prerequisites": [],
                "objectives": ["Explain supervised learning"],
                "estimated_minutes": 20,
                "difficulty": "easy",
                "topics": [
                    {
                        "title": "Supervised Learning",
                        "description": "Using labeled data to train predictive models.",
                        "key_concepts": ["labeled dataset", "training", "predictions"],
                        "difficulty": "easy",
                        "estimated_minutes": 15,
                    }
                ],
            }
        ],
    }
    questions = {
        "questions": [
            {
                "question": "Explain supervised learning in your own words.",
                "expected_concepts": ["labeled dataset", "model training", "predictions"],
                "difficulty": "easy",
                "reference_points": ["Uses labeled pairs to train models."],
            }
        ]
    }

    mock_client = MagicMock()
    mock_client.chat.completions_v2.side_effect = [
        _fake_chat_response(json.dumps(structure)),
        _fake_chat_response(json.dumps(roadmap)),
        _fake_chat_response(json.dumps(questions)),
    ]
    monkeypatch.setattr("backend.services.llm_service.get_sarvam_client", lambda: mock_client)

    assert client.post(f"/api/materials/{mat_id}/process").status_code == 200
    rm = client.post(
        f"/api/materials/{mat_id}/roadmap",
        json={
            "learning_goal": "Interview readiness",
            "available_time": "1 hour",
            "current_knowledge": "Beginner",
        },
    )
    assert rm.status_code == 201
    topic_id = rm.get_json()["roadmap"]["modules"][0]["topics"][0]["id"]

    q_resp = client.post(f"/api/learning/topics/{topic_id}/questions", json={"difficulty": "easy", "count": 1})
    assert q_resp.status_code == 201
    assessment_id = q_resp.get_json()["assessment"]["id"]
    return topic_id, assessment_id, mock_client


# ---------------------------------------------------------------------------
# Capabilities & SDK-verified speakers/languages
# ---------------------------------------------------------------------------

def test_ai_status_exposes_only_sdk_verified_languages_and_speakers(client, app):
    _register(client)
    resp = client.get("/api/ai/status")
    assert resp.status_code == 200
    ai = resp.get_json()["ai"]
    assert app.config["SARVAM_API_KEY"] not in resp.get_data(as_text=True)

    assert set(ai["stt_languages"]) == SUPPORTED_STT_LANGUAGES
    assert set(ai["tts_languages"]) == SUPPORTED_TTS_LANGUAGES
    assert "te-IN" in ai["tts_languages"]
    assert "en-IN" in ai["tts_languages"]
    assert "unknown" in ai["stt_languages"]

    for lang, speakers in ai["recommended_speakers"].items():
        assert lang in SUPPORTED_TTS_LANGUAGES
        assert speakers
        for sp in speakers:
            assert sp in VALID_V4_SPEAKERS

    assert set(RECOMMENDED_V4_SPEAKERS["te-IN"]).issubset(VALID_V4_SPEAKERS)


# ---------------------------------------------------------------------------
# Speech-to-text (browser WebM recording, codemix, errors, validation)
# ---------------------------------------------------------------------------

def test_transcribe_accepts_browser_webm_codemix_and_handles_failures(client, app, monkeypatch):
    assert client.post("/api/ai/transcribe").status_code == 401
    _register(client)

    # Empty recording
    empty = client.post(
        "/api/ai/transcribe",
        data={"audio": (io.BytesIO(b""), "voice_answer.webm", "audio/webm")},
        content_type="multipart/form-data",
    )
    assert empty.status_code == 400

    # Invalid file type
    invalid = client.post(
        "/api/ai/transcribe",
        data={"audio": (io.BytesIO(b"hello"), "bad.txt", "text/plain")},
        content_type="multipart/form-data",
    )
    assert invalid.status_code == 400

    # Oversized recording
    app.config["MAX_AUDIO_FILE_SIZE"] = 8
    oversized = client.post(
        "/api/ai/transcribe",
        data={"audio": (io.BytesIO(b"x" * 20), "voice_answer.webm", "audio/webm")},
        content_type="multipart/form-data",
    )
    assert oversized.status_code == 400
    app.config["MAX_AUDIO_FILE_SIZE"] = 10 * 1024 * 1024

    # Valid mocked browser WebM recording
    mock_client = MagicMock()
    mock_client.speech_to_text.transcribe.return_value = SimpleNamespace(
        request_id="req_stt_voice",
        transcript="Supervised learning lo manaki labelled dataset untundi. Model training chesi predictions generate chestundi.",
        language_code="te-IN",
        language_probability=0.95,
    )
    monkeypatch.setattr("backend.services.speech_service.get_sarvam_client", lambda: mock_client)

    ok = client.post(
        "/api/ai/transcribe",
        data={
            "audio": (io.BytesIO(b"\x1a\x45\xdf\xa3mockwebm"), "voice_answer.webm", "audio/webm"),
            "language_code": "unknown",
            "mode": "codemix",
        },
        content_type="multipart/form-data",
    )
    assert ok.status_code == 200
    tr = ok.get_json()["transcription"]
    assert tr["model"] == "saaras:v4"
    assert tr["mode"] == "codemix"
    assert "labelled dataset" in tr["transcript"]

    # Upstream Sarvam failure returns safe 503
    mock_client.speech_to_text.transcribe.side_effect = ServiceUnavailableError(body="down")
    failed = client.post(
        "/api/ai/transcribe",
        data={"audio": (io.BytesIO(b"\x1a\x45\xdf\xa3mockwebm"), "voice_answer.webm", "audio/webm")},
        content_type="multipart/form-data",
    )
    assert failed.status_code == 503
    assert failed.get_json()["code"] == "sarvam_unavailable"


# ---------------------------------------------------------------------------
# Text-to-speech (validation, missing speaker, playable WAV output)
# ---------------------------------------------------------------------------

def test_tts_validation_and_playable_audio_response(client, app, monkeypatch):
    _register(client)

    assert client.post("/api/ai/speak", json={"text": "", "language_code": "en-IN"}).status_code == 400
    assert client.post("/api/ai/speak", json={"text": "Hello", "language_code": "zz-ZZ"}).status_code == 400
    assert (
        client.post(
            "/api/ai/speak",
            json={"text": "Hello", "language_code": "en-IN", "speaker": "invented_voice"},
        ).status_code
        == 400
    )

    app.config["SARVAM_TTS_SPEAKER"] = ""
    missing_speaker = client.post(
        "/api/ai/speak",
        json={"text": "Hello", "language_code": "en-IN"},
    )
    assert missing_speaker.status_code == 400

    fake_wav = b"RIFF\x24\x00\x00\x00WAVEfmt "
    mock_client = MagicMock()
    mock_client.text_to_speech.convert.return_value = SimpleNamespace(
        request_id="req_tts_voice",
        audios=[base64.b64encode(fake_wav).decode("ascii")],
    )
    monkeypatch.setattr("backend.services.tts_service.get_sarvam_client", lambda: mock_client)

    ok = client.post(
        "/api/ai/speak",
        json={
            "text": "You scored 88 out of 100. Great explanation of supervised learning.",
            "language_code": "en-IN",
            "speaker": "aparna_en_edtech",
        },
    )
    assert ok.status_code == 200
    assert ok.mimetype == "audio/wav"
    assert ok.data == fake_wav
    assert ok.headers["X-Sarvam-Speaker"] == "aparna_en_edtech"
    assert ok.headers["X-Sarvam-Language"] == "en-IN"
    assert ok.headers["X-Sarvam-Model"] == "bulbul:v4-flash"


# ---------------------------------------------------------------------------
# End-to-end voice assessment -> persisted score -> spoken feedback -> isolation
# ---------------------------------------------------------------------------

def test_voice_assessment_persistence_spoken_feedback_and_isolation(app, client, monkeypatch):
    _register(client, username="speaker_a", email="a@example.com")
    topic_id, assessment_id, mock_client = _create_topic_with_question(client, monkeypatch)

    # 1. Mock STT transcription of Telugu-English code-mixed spoken answer
    mock_client.speech_to_text.transcribe.return_value = SimpleNamespace(
        request_id="stt_1",
        transcript="Supervised learning lo manaki labelled dataset untundi. Model training chesi predictions generate chestundi.",
        language_code="te-IN",
        language_probability=0.94,
    )
    monkeypatch.setattr("backend.services.speech_service.get_sarvam_client", lambda: mock_client)

    stt_resp = client.post(
        "/api/ai/transcribe",
        data={"audio": (io.BytesIO(b"\x1a\x45\xdf\xa3audio"), "ans.webm", "audio/webm")},
        content_type="multipart/form-data",
    )
    assert stt_resp.status_code == 200
    transcript = stt_resp.get_json()["transcription"]["transcript"]

    # 2. Submit reviewed transcript to Phase 3 evaluator
    mock_client.chat.completions_v2.side_effect = [
        _fake_chat_response(
            json.dumps(
                {
                    "correctness_score": 90,
                    "concept_coverage_score": 90,
                    "concept_coverage": "Covered labeled dataset, training, and predictions.",
                    "missing_concepts": [],
                    "technical_accuracy_score": 85,
                    "technical_accuracy": "Accurate concept understanding.",
                    "clarity_score": 90,
                    "clarity": "Clear Telugu-English explanation.",
                    "improvement_suggestions": ["Mention classification vs regression examples."],
                    "overall_score": 89,
                }
            )
        ),
        _fake_chat_response("Great job explaining labeled data and predictions! Add a regression example next."),
    ]
    eval_resp = client.post(
        f"/api/learning/topics/{topic_id}/evaluate",
        json={
            "assessment_id": assessment_id,
            "question_index": 0,
            "student_answer": transcript,
            "language": "te-IN",
            "include_feedback": True,
        },
    )
    assert eval_resp.status_code == 201
    result = eval_resp.get_json()["result"]
    assert result["overall_score"] == 89

    with app.app_context():
        saved = db.session.get(AssessmentResult, result["id"])
        assert saved is not None
        assert saved.overall_score == 89
        assert "labelled dataset" in saved.student_answer

    # 3. Synthesize spoken feedback directly from saved feedback_text without re-evaluating
    mock_client.text_to_speech.convert.return_value = SimpleNamespace(
        request_id="tts_fb",
        audios=[base64.b64encode(b"RIFFfeedbackwav").decode("ascii")],
    )
    monkeypatch.setattr("backend.services.tts_service.get_sarvam_client", lambda: mock_client)
    llm_calls_before = mock_client.chat.completions_v2.call_count

    tts_resp = client.post(
        "/api/ai/speak",
        json={
            "text": result["feedback_text"],
            "language_code": "te-IN",
            "speaker": "kavitha_te_conversation",
        },
    )
    assert tts_resp.status_code == 200
    assert tts_resp.mimetype == "audio/wav"
    assert mock_client.chat.completions_v2.call_count == llm_calls_before

    # 4. Cross-user isolation on voice assessment
    client.post("/api/logout")
    _register(client, username="speaker_b", email="b@example.com")
    assert client.post(f"/api/learning/topics/{topic_id}/evaluate", json={"student_answer": "hack"}).status_code == 404
    assert client.get(f"/api/assessments/{assessment_id}/results").status_code == 404


# ---------------------------------------------------------------------------
# Frontend template & safe JS implementation checks
# ---------------------------------------------------------------------------

def test_voice_studio_template_and_safe_js_contract():
    root = Path(__file__).resolve().parent.parent
    dashboard_html = (root / "frontend" / "templates" / "dashboard.html").read_text(encoding="utf-8")
    voice_js = (root / "frontend" / "static" / "js" / "voice_studio.js").read_text(encoding="utf-8")

    # Required Voice Studio UI elements present
    for element_id in (
        "voice-studio",
        "vsRecordBtn",
        "vsStopBtn",
        "vsTimer",
        "vsTranscript",
        "vsSubmitAnswerBtn",
        "vsListenFeedbackBtn",
        "vsPlayPauseBtn",
        "vsReplayBtn",
        "vsStopAudioBtn",
        "leListenExplanationBtn",
        "leStopExplanationBtn",
    ):
        assert element_id in dashboard_html

    # Safe frontend practices enforced (zero actual .innerHTML usage in code)
    assert ".innerHTML" not in voice_js
    assert "outerHTML" not in voice_js
    assert "revokeObjectURL" in voice_js
    assert "getTracks" in voice_js
    assert "multipart/form-data" not in voice_js
    assert "SARVAM_API_KEY" not in voice_js
    assert "selectSupportedMimeType" in voice_js
    assert "Recording was empty" in voice_js
