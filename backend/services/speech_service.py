"""Speech-to-text service powered by Sarvam Saaras v4 (saaras:v4)."""

from __future__ import annotations

import os
import tempfile
import typing
from pathlib import Path
from typing import Any

from sarvamai.types.speech_to_text_language import SpeechToTextLanguage
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from backend.services.sarvam_client import (
    SarvamInvalidResponseError,
    SarvamValidationError,
    get_sarvam_client,
    get_sarvam_config,
    map_sarvam_exception,
)


def _extract_literal_values(type_alias: Any) -> frozenset[str]:
    values: list[str] = []
    for arg in typing.get_args(type_alias):
        if typing.get_origin(arg) is typing.Literal:
            values.extend(str(item) for item in typing.get_args(arg))
    return frozenset(values)


SUPPORTED_STT_LANGUAGES: frozenset[str] = _extract_literal_values(SpeechToTextLanguage)

# Documented audio formats accepted by POST /speech-to-text (Saaras v4).
SUPPORTED_AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".wav",
        ".mp3",
        ".aac",
        ".flac",
        ".ogg",
        ".opus",
        ".m4a",
        ".mp4",
        ".aiff",
        ".amr",
        ".wma",
        ".webm",
    }
)

SUPPORTED_AUDIO_MIME_TYPES: frozenset[str] = frozenset(
    {
        "audio/wav",
        "audio/x-wav",
        "audio/wave",
        "audio/mpeg",
        "audio/mp3",
        "audio/x-mp3",
        "audio/mpeg3",
        "audio/x-mpeg-3",
        "audio/aac",
        "audio/x-aac",
        "audio/flac",
        "audio/x-flac",
        "audio/ogg",
        "audio/opus",
        "audio/mp4",
        "audio/x-m4a",
        "audio/m4a",
        "audio/aiff",
        "audio/x-aiff",
        "audio/amr",
        "audio/x-ms-wma",
        "audio/webm",
        "video/webm",
        "video/mp4",
        "application/octet-stream",
    }
)


def _validate_audio_upload(audio_file: Any, max_size_bytes: int) -> tuple[str, str, bytes]:
    """Validate uploaded audio FileStorage and return (safe_filename, extension, raw_bytes)."""
    if not isinstance(audio_file, FileStorage):
        raise SarvamValidationError("An audio file upload is required.")

    raw_name = audio_file.filename or ""
    safe_name = secure_filename(raw_name)
    if not safe_name:
        raise SarvamValidationError("Uploaded audio file must have a valid filename.")

    ext = Path(safe_name).suffix.lower()
    if ext not in SUPPORTED_AUDIO_EXTENSIONS:
        allowed = ", ".join(sorted(SUPPORTED_AUDIO_EXTENSIONS))
        raise SarvamValidationError(
            f"Unsupported audio format '{ext or 'none'}'. Allowed formats: {allowed}."
        )

    mime_type = (audio_file.mimetype or "").split(";")[0].strip().lower()
    if mime_type and mime_type not in SUPPORTED_AUDIO_MIME_TYPES:
        raise SarvamValidationError(f"Unsupported audio MIME type '{mime_type}'.")

    # Read up to max_size_bytes + 1 so oversized payloads are rejected safely in memory.
    audio_file.stream.seek(0)
    raw_bytes = audio_file.stream.read(max_size_bytes + 1)
    if not raw_bytes:
        raise SarvamValidationError("Uploaded audio file is empty.")
    if len(raw_bytes) > max_size_bytes:
        max_mb = max_size_bytes // (1024 * 1024)
        raise SarvamValidationError(
            f"Audio file exceeds the maximum allowed size of {max_mb} MB."
        )

    return safe_name, ext, raw_bytes


def transcribe_audio(
    audio_file: FileStorage,
    language_code: str | None = None,
    *,
    mode: str = "codemix",
) -> dict[str, Any]:
    """Transcribe an uploaded audio file using Sarvam Saaras v4.

    Defaults to ``language_code="unknown"`` (automatic detection) and
    ``mode="codemix"`` so natural Telugu-English and Indian code-mixed speech
    is preserved faithfully.
    """
    cfg = get_sarvam_config()
    safe_name, ext, raw_bytes = _validate_audio_upload(audio_file, cfg["max_audio_file_size"])

    resolved_language = (language_code or "unknown").strip() or "unknown"
    if SUPPORTED_STT_LANGUAGES and resolved_language not in SUPPORTED_STT_LANGUAGES:
        raise SarvamValidationError(
            f"Unsupported language_code '{resolved_language}' for speech-to-text."
        )

    allowed_modes = {"transcribe", "translate", "verbatim", "translit", "codemix"}
    resolved_mode = (mode or "codemix").strip().lower()
    if resolved_mode not in allowed_modes:
        raise SarvamValidationError(
            f"Unsupported transcription mode '{resolved_mode}'."
        )

    client = get_sarvam_client()
    temp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            tmp.write(raw_bytes)
            temp_path = tmp.name

        mime_type = (audio_file.mimetype or "").split(";")[0].strip().lower() or "application/octet-stream"
        with open(temp_path, "rb") as handle:
            response = client.speech_to_text.transcribe(
                file=(safe_name, handle, mime_type),
                model=cfg["stt_model"],
                mode=resolved_mode,
                language_code=resolved_language,
            )
    except Exception as exc:
        raise map_sarvam_exception(exc, api_key=cfg["api_key"]) from exc
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass

    transcript = getattr(response, "transcript", None)
    if transcript is None and isinstance(response, dict):
        transcript = response.get("transcript")
    if not isinstance(transcript, str):
        raise SarvamInvalidResponseError(
            "Sarvam AI returned an invalid speech-to-text response."
        )

    detected_language = getattr(response, "language_code", None)
    if detected_language is None and isinstance(response, dict):
        detected_language = response.get("language_code")

    language_probability = getattr(response, "language_probability", None)
    if language_probability is None and isinstance(response, dict):
        language_probability = response.get("language_probability")

    request_id = getattr(response, "request_id", None)
    if request_id is None and isinstance(response, dict):
        request_id = response.get("request_id")

    return {
        "transcript": transcript.strip(),
        "language_code": detected_language or resolved_language,
        "language_probability": language_probability,
        "request_id": request_id,
        "model": cfg["stt_model"],
        "mode": resolved_mode,
    }
