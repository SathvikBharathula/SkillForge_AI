"""Authenticated API routes exposing Sarvam AI Phase 2 services."""

from __future__ import annotations

from typing import Any

from flask import Blueprint, Response, jsonify, request
from flask.typing import ResponseReturnValue

from backend.routes.auth_routes import login_required_api
from backend.services.llm_service import (
    evaluate_answer,
    generate_explanation,
    generate_feedback,
    generate_questions,
)
from backend.services.sarvam_client import (
    SarvamServiceError,
    SarvamValidationError,
    get_ai_status,
)
from backend.services.speech_service import transcribe_audio
from backend.services.tts_service import generate_speech

ai_bp = Blueprint("ai", __name__, url_prefix="/api/ai")


def _json_error(error: SarvamServiceError) -> ResponseReturnValue:
    """Serialize a safe SarvamServiceError to a consistent JSON error response."""
    return (
        jsonify(
            {
                "status": "error",
                "code": error.code,
                "message": error.message,
            }
        ),
        error.status_code,
    )


def _extract_json_object() -> dict[str, Any]:
    """Ensure the request body is a JSON object or raise SarvamValidationError."""
    if not request.is_json:
        raise SarvamValidationError("Request body must be valid JSON.")
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise SarvamValidationError("Invalid JSON payload.")
    return payload


@ai_bp.get("/status")
@login_required_api
def ai_status() -> ResponseReturnValue:
    """Return safe Sarvam AI configuration status (never exposes the API key)."""
    return (
        jsonify(
            {
                "status": "success",
                "ai": get_ai_status(),
            }
        ),
        200,
    )


@ai_bp.post("/explain")
@login_required_api
def ai_explain() -> ResponseReturnValue:
    """Generate a structured explanation for a requested topic."""
    try:
        payload = _extract_json_object()
        result = generate_explanation(
            topic=payload.get("topic"),
            context=payload.get("context", ""),
            language=payload.get("language", "en-IN"),
        )
    except SarvamServiceError as exc:
        return _json_error(exc)

    return (
        jsonify(
            {
                "status": "success",
                "explanation": result,
            }
        ),
        200,
    )


@ai_bp.post("/questions")
@login_required_api
def ai_questions() -> ResponseReturnValue:
    """Generate structured technical questions for a topic and difficulty."""
    try:
        payload = _extract_json_object()
        raw_count = payload.get("count", 3)
        result = generate_questions(
            topic=payload.get("topic"),
            difficulty=payload.get("difficulty", "medium"),
            count=raw_count,
            context=payload.get("context", ""),
        )
    except SarvamServiceError as exc:
        return _json_error(exc)

    return (
        jsonify(
            {
                "status": "success",
                "data": result,
            }
        ),
        200,
    )


@ai_bp.post("/evaluate")
@login_required_api
def ai_evaluate() -> ResponseReturnValue:
    """Evaluate a student's answer using the transparent multilingual rubric."""
    try:
        payload = _extract_json_object()
        language = payload.get("language", "en-IN")
        evaluation = evaluate_answer(
            question=payload.get("question"),
            expected_concepts=payload.get("expected_concepts"),
            student_answer=payload.get("student_answer"),
            language=language,
        )
        include_feedback = bool(payload.get("include_feedback", False))
        feedback = (
            generate_feedback(evaluation, language=language)
            if include_feedback
            else None
        )
    except SarvamServiceError as exc:
        return _json_error(exc)

    body: dict[str, Any] = {
        "status": "success",
        "evaluation": evaluation,
    }
    if feedback is not None:
        body["feedback"] = feedback

    return jsonify(body), 200


@ai_bp.post("/transcribe")
@login_required_api
def ai_transcribe() -> ResponseReturnValue:
    """Transcribe an uploaded audio file via Sarvam Saaras v4."""
    try:
        audio_file = request.files.get("audio")
        language_code = request.form.get("language_code") or request.form.get("language") or None
        mode = request.form.get("mode", "codemix")
        result = transcribe_audio(
            audio_file=audio_file,
            language_code=language_code,
            mode=mode,
        )
    except SarvamServiceError as exc:
        return _json_error(exc)

    return (
        jsonify(
            {
                "status": "success",
                "transcription": result,
            }
        ),
        200,
    )


@ai_bp.post("/speak")
@login_required_api
def ai_speak() -> ResponseReturnValue:
    """Synthesize speech using Sarvam Bulbul v4 Flash and return playable audio."""
    try:
        payload = _extract_json_object()
        language_code = payload.get("language_code") or payload.get("language")
        result = generate_speech(
            text=payload.get("text"),
            language_code=language_code,
            speaker=payload.get("speaker"),
            output_audio_codec=payload.get("output_audio_codec", "wav"),
        )
    except SarvamServiceError as exc:
        return _json_error(exc)

    response = Response(result["audio_bytes"], status=200, mimetype=result["content_type"])
    response.headers["Content-Disposition"] = f'inline; filename="skillforge_tts.{result["codec"]}"'
    response.headers["X-Sarvam-Model"] = result["model"]
    response.headers["X-Sarvam-Speaker"] = result["speaker"]
    response.headers["X-Sarvam-Language"] = result["language_code"]
    response.headers["Cache-Control"] = "no-store"
    return response
