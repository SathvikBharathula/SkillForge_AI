"""Reusable Sarvam AI SDK client wrapper and safe error translation layer."""

from __future__ import annotations

import logging
from typing import Any

import httpx
from flask import current_app, has_app_context
from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError
from sarvamai.environment import SarvamAIEnvironment
from sarvamai.errors import (
    BadGatewayError,
    BadRequestError,
    ContentTooLargeError,
    ForbiddenError,
    GatewayTimeoutError,
    InternalServerError,
    RequestTimeoutError,
    ServiceUnavailableError,
    TooManyRequestsError,
    UnauthorizedError,
    UnprocessableEntityError,
)

logger = logging.getLogger(__name__)
DEFAULT_BASE_URL = "https://api.sarvam.ai"


class SarvamServiceError(Exception):
    """Base safe exception raised by SkillForge AI Sarvam services."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 502,
        code: str = "sarvam_error",
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


class SarvamConfigError(SarvamServiceError):
    """Raised when required Sarvam AI configuration (e.g., API key) is missing."""

    def __init__(
        self,
        message: str = "Sarvam AI is not configured on this server. Set SARVAM_API_KEY in .env to enable AI features.",
    ) -> None:
        super().__init__(message, status_code=503, code="sarvam_not_configured")


class SarvamValidationError(SarvamServiceError):
    """Raised when caller inputs fail validation before or during an API request."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=400, code="validation_error")


class SarvamAuthError(SarvamServiceError):
    """Raised when Sarvam AI rejects credentials or access permissions."""

    def __init__(
        self,
        message: str = "Authentication with Sarvam AI failed. Verify server credentials.",
    ) -> None:
        super().__init__(message, status_code=502, code="sarvam_auth_error")


class SarvamRateLimitError(SarvamServiceError):
    """Raised when Sarvam AI rate limits or throttles requests."""

    def __init__(
        self,
        message: str = "Sarvam AI rate limit reached. Please wait a moment and try again.",
    ) -> None:
        super().__init__(message, status_code=429, code="sarvam_rate_limited")


class SarvamNetworkError(SarvamServiceError):
    """Raised on network timeouts or connectivity failures reaching Sarvam AI."""

    def __init__(
        self,
        message: str = "Could not reach Sarvam AI in time. Please try again shortly.",
    ) -> None:
        super().__init__(message, status_code=504, code="sarvam_network_error")


class SarvamInvalidResponseError(SarvamServiceError):
    """Raised when Sarvam AI returns empty, truncated, malformed, or schema-invalid output."""

    def __init__(
        self,
        message: str = "Received an invalid response from Sarvam AI. Please try again.",
        *,
        code: str = "sarvam_invalid_response",
    ) -> None:
        super().__init__(message, status_code=502, code=code)


def sanitize_error_text(text: str, api_key: str = "") -> str:
    """Redact any accidental occurrence of the API key from error strings."""
    cleaned = str(text or "").strip()
    if api_key and api_key in cleaned:
        cleaned = cleaned.replace(api_key, "[REDACTED]")
    return cleaned


def get_sarvam_config() -> dict[str, Any]:
    """Read Sarvam AI settings from the active Flask application configuration."""
    cfg = current_app.config
    return {
        "api_key": str(cfg.get("SARVAM_API_KEY", "") or "").strip(),
        "chat_model": str(cfg.get("SARVAM_CHAT_MODEL", "sarvam-105b") or "sarvam-105b").strip(),
        "stt_model": str(cfg.get("SARVAM_STT_MODEL", "saaras:v4") or "saaras:v4").strip(),
        "tts_model": str(cfg.get("SARVAM_TTS_MODEL", "bulbul:v4-flash") or "bulbul:v4-flash").strip(),
        "tts_speaker": str(cfg.get("SARVAM_TTS_SPEAKER", "") or "").strip(),
        "base_url": str(cfg.get("SARVAM_API_BASE_URL", DEFAULT_BASE_URL) or DEFAULT_BASE_URL)
        .strip()
        .rstrip("/"),
        "timeout": float(cfg.get("SARVAM_REQUEST_TIMEOUT", 60.0)),
        "max_audio_file_size": int(cfg.get("MAX_AUDIO_FILE_SIZE", 10 * 1024 * 1024)),
    }


def is_sarvam_configured() -> bool:
    """Return True when a non-empty Sarvam API key is configured."""
    return bool(get_sarvam_config()["api_key"])


def get_ai_status() -> dict[str, Any]:
    """Return safe configuration metadata for /api/ai/status (never includes the key)."""
    from backend.services.speech_service import SUPPORTED_STT_LANGUAGES
    from backend.services.tts_service import get_tts_capabilities

    cfg = get_sarvam_config()
    tts_caps = get_tts_capabilities()
    return {
        "configured": bool(cfg["api_key"]),
        "models": {
            "chat": cfg["chat_model"],
            "stt": cfg["stt_model"],
            "tts": cfg["tts_model"],
        },
        "base_url": cfg["base_url"],
        "tts_speaker_configured": bool(cfg["tts_speaker"]),
        "default_tts_speaker": cfg["tts_speaker"] or None,
        "stt_languages": sorted(SUPPORTED_STT_LANGUAGES),
        "tts_languages": tts_caps["supported_languages"],
        "tts_max_text_length": tts_caps["max_text_length"],
        "recommended_speakers": tts_caps["recommended_speakers"],
    }


def _build_environment(base_url: str) -> SarvamAIEnvironment:
    """Build a SarvamAIEnvironment targeting the configured REST base URL."""
    if base_url == DEFAULT_BASE_URL:
        return SarvamAIEnvironment.PRODUCTION

    ws_url = base_url.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    return SarvamAIEnvironment(
        base=base_url,
        creative=f"{base_url}/dubbing",
        production=ws_url,
    )


def get_sarvam_client() -> SarvamAI:
    """Initialize and return a configured official SarvamAI SDK client.

    Raises:
        SarvamConfigError: If SARVAM_API_KEY is missing.
    """
    cfg = get_sarvam_config()
    api_key = cfg["api_key"]
    if not api_key:
        raise SarvamConfigError()

    return SarvamAI(
        api_subscription_key=api_key,
        environment=_build_environment(cfg["base_url"]),
        timeout=cfg["timeout"],
    )


def map_sarvam_exception(exc: Exception, *, api_key: str = "") -> SarvamServiceError:
    """Translate SDK/HTTP exceptions into safe SkillForge service exceptions."""
    if isinstance(exc, SarvamServiceError):
        return exc

    if not api_key:
        try:
            api_key = get_sarvam_config()["api_key"]
        except RuntimeError:
            api_key = ""

    if isinstance(exc, (UnauthorizedError, ForbiddenError)):
        return SarvamAuthError()

    if isinstance(exc, TooManyRequestsError):
        return SarvamRateLimitError()

    if isinstance(exc, (BadRequestError, UnprocessableEntityError, ContentTooLargeError)):
        return SarvamValidationError(
            "Sarvam AI rejected the request parameters or payload. Please check your inputs and try again."
        )

    if isinstance(exc, (RequestTimeoutError, GatewayTimeoutError, httpx.TimeoutException)):
        return SarvamNetworkError("The request to Sarvam AI timed out. Please try again.")

    if isinstance(exc, (httpx.RequestError, ConnectionError)):
        return SarvamNetworkError("Unable to connect to Sarvam AI right now. Please try again.")

    if isinstance(exc, (BadGatewayError, InternalServerError, ServiceUnavailableError)):
        return SarvamServiceError(
            "Sarvam AI is temporarily unavailable. Please try again shortly.",
            status_code=503,
            code="sarvam_unavailable",
        )

    if isinstance(exc, ApiError):
        status = exc.status_code or 502
        if status == 401 or status == 403:
            return SarvamAuthError()
        if status == 429:
            return SarvamRateLimitError()
        if 400 <= status < 500:
            return SarvamValidationError("Sarvam AI could not process the request.")
        return SarvamServiceError("Sarvam AI returned an unexpected error.")

    # Log sanitized detail server-side only; never expose raw internals or secrets to clients.
    sanitized = sanitize_error_text(str(exc), api_key)
    active_logger = current_app.logger if has_app_context() else logger
    active_logger.warning("Unexpected Sarvam SDK error (%s): %s", type(exc).__name__, sanitized[:300])
    return SarvamServiceError("An unexpected error occurred while calling Sarvam AI.")
