"""Text-to-speech service powered by Sarvam Bulbul v4 Flash (bulbul:v4-flash)."""

from __future__ import annotations

import base64
import binascii
import typing
from typing import Any

from sarvamai.types.text_to_speech_language import TextToSpeechLanguage
from sarvamai.types.text_to_speech_output_audio_codec import TextToSpeechOutputAudioCodec
from sarvamai.types.text_to_speech_speaker import TextToSpeechSpeaker

from backend.services.sarvam_client import (
    SarvamInvalidResponseError,
    SarvamValidationError,
    get_sarvam_client,
    get_sarvam_config,
    map_sarvam_exception,
)

# Documented REST API limit for POST /text-to-speech (Bulbul v4 Flash).
MAX_TTS_TEXT_LENGTH = 2500

CODEC_MIME_TYPES: dict[str, str] = {
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "ogg": "audio/ogg",
    "opus": "audio/opus",
    "flac": "audio/flac",
    "aac": "audio/aac",
    "linear16": "audio/pcm",
    "mulaw": "audio/basic",
    "alaw": "audio/basic",
}


def _extract_literal_values(type_alias: Any) -> frozenset[str]:
    values: list[str] = []
    for arg in typing.get_args(type_alias):
        if typing.get_origin(arg) is typing.Literal:
            values.extend(str(item) for item in typing.get_args(arg))
    return frozenset(values)


SUPPORTED_TTS_LANGUAGES: frozenset[str] = _extract_literal_values(TextToSpeechLanguage)
SUPPORTED_TTS_CODECS: frozenset[str] = _extract_literal_values(TextToSpeechOutputAudioCodec)
_ALL_SDK_SPEAKERS: frozenset[str] = _extract_literal_values(TextToSpeechSpeaker)

# Bulbul v4 Flash persona IDs follow the documented <name>_<language>_<style> pattern.
VALID_V4_SPEAKERS: frozenset[str] = frozenset(s for s in _ALL_SDK_SPEAKERS if "_" in s)
VALID_V3_SPEAKERS: frozenset[str] = frozenset(s for s in _ALL_SDK_SPEAKERS if "_" not in s)


# Verified Bulbul v4 Flash persona voices (strictly filtered against SDK literals).
_CANDIDATE_RECOMMENDED_SPEAKERS: dict[str, tuple[str, ...]] = {
    "en-IN": ("aparna_en_edtech", "kalpit_en_edtech", "dev_en_conversational", "sarang_en_narration"),
    "te-IN": ("kavitha_te_conversation", "kavitha_te_narration", "pooja_te_conversation", "tarun_te_narration"),
    "hi-IN": ("ishita_hi_edtech", "aayan_hi_conversational", "kavya_hi_conversational"),
    "ta-IN": ("gokul_ta_narration", "vijay_ta_narration"),
    "kn-IN": ("chaitra_kn_conversation", "chetan_kn_conversation"),
}

RECOMMENDED_V4_SPEAKERS: dict[str, list[str]] = {
    lang: [sp for sp in speakers if not VALID_V4_SPEAKERS or sp in VALID_V4_SPEAKERS]
    for lang, speakers in _CANDIDATE_RECOMMENDED_SPEAKERS.items()
}


def get_tts_capabilities() -> dict[str, Any]:
    """Return verified SDK-backed TTS languages, codecs, and recommended persona speakers."""
    return {
        "supported_languages": sorted(SUPPORTED_TTS_LANGUAGES),
        "supported_codecs": sorted(SUPPORTED_TTS_CODECS),
        "max_text_length": MAX_TTS_TEXT_LENGTH,
        "recommended_speakers": {k: list(v) for k, v in RECOMMENDED_V4_SPEAKERS.items() if v},
    }


def _validate_speaker(speaker: str, model: str) -> str:
    cleaned = speaker.strip()
    if not cleaned:
        raise SarvamValidationError(
            "A valid TTS speaker is required. Provide 'speaker' in the request or set SARVAM_TTS_SPEAKER in .env."
        )

    if model == "bulbul:v4-flash":
        if VALID_V4_SPEAKERS and cleaned not in VALID_V4_SPEAKERS:
            raise SarvamValidationError(
                f"Speaker '{cleaned}' is not a valid Bulbul v4 Flash persona voice ID."
            )
    elif model == "bulbul:v3":
        if VALID_V3_SPEAKERS and cleaned not in VALID_V3_SPEAKERS:
            raise SarvamValidationError(
                f"Speaker '{cleaned}' is not a valid Bulbul v3 speaker ID."
            )
    elif _ALL_SDK_SPEAKERS and cleaned not in _ALL_SDK_SPEAKERS:
        raise SarvamValidationError(f"Speaker '{cleaned}' is not recognized by Sarvam AI.")

    return cleaned


def generate_speech(
    text: str,
    language_code: str,
    speaker: str | None = None,
    *,
    output_audio_codec: str = "wav",
) -> dict[str, Any]:
    """Synthesize text to playable audio bytes using Sarvam Bulbul v4 Flash."""
    if not isinstance(text, str) or not text.strip():
        raise SarvamValidationError("text is required and must be a non-empty string.")
    clean_text = text.strip()
    if len(clean_text) > MAX_TTS_TEXT_LENGTH:
        raise SarvamValidationError(
            f"text exceeds the Sarvam REST API limit of {MAX_TTS_TEXT_LENGTH} characters."
        )

    if not isinstance(language_code, str) or not language_code.strip():
        raise SarvamValidationError("language_code is required.")
    clean_language = language_code.strip()
    if SUPPORTED_TTS_LANGUAGES and clean_language not in SUPPORTED_TTS_LANGUAGES:
        allowed_langs = ", ".join(sorted(SUPPORTED_TTS_LANGUAGES))
        raise SarvamValidationError(
            f"Unsupported language_code '{clean_language}' for TTS. Supported: {allowed_langs}."
        )

    clean_codec = (output_audio_codec or "wav").strip().lower()
    if SUPPORTED_TTS_CODECS and clean_codec not in SUPPORTED_TTS_CODECS:
        raise SarvamValidationError(f"Unsupported output_audio_codec '{clean_codec}'.")

    if speaker is not None and not isinstance(speaker, str):
        raise SarvamValidationError("speaker must be a string.")

    cfg = get_sarvam_config()
    resolved_speaker = _validate_speaker(
        speaker if speaker is not None and speaker.strip() else cfg["tts_speaker"],
        cfg["tts_model"],
    )

    client = get_sarvam_client()
    try:
        response = client.text_to_speech.convert(
            text=clean_text,
            language_code=clean_language,
            model=cfg["tts_model"],
            speaker=resolved_speaker,
            output_audio_codec=clean_codec,
        )
    except Exception as exc:
        raise map_sarvam_exception(exc, api_key=cfg["api_key"]) from exc

    audios = getattr(response, "audios", None)
    if audios is None and isinstance(response, dict):
        audios = response.get("audios")

    if not audios or not isinstance(audios, list) or not isinstance(audios[0], str):
        raise SarvamInvalidResponseError(
            "Sarvam AI returned no playable audio data."
        )

    try:
        audio_bytes = base64.b64decode(audios[0], validate=True)
    except (binascii.Error, ValueError) as exc:
        raise SarvamInvalidResponseError(
            "Sarvam AI returned malformed base64 audio data."
        ) from exc

    if not audio_bytes:
        raise SarvamInvalidResponseError("Sarvam AI returned empty audio bytes.")

    request_id = getattr(response, "request_id", None)
    if request_id is None and isinstance(response, dict):
        request_id = response.get("request_id")

    return {
        "audio_bytes": audio_bytes,
        "content_type": CODEC_MIME_TYPES.get(clean_codec, "application/octet-stream"),
        "codec": clean_codec,
        "speaker": resolved_speaker,
        "language_code": clean_language,
        "model": cfg["tts_model"],
        "request_id": request_id,
    }
