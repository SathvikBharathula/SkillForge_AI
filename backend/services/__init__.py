"""Service layer package for SkillForge AI business logic and Sarvam AI integrations."""

from backend.services.llm_service import (
    evaluate_answer,
    generate_explanation,
    generate_feedback,
    generate_questions,
)
from backend.services.sarvam_client import (
    SarvamAuthError,
    SarvamConfigError,
    SarvamInvalidResponseError,
    SarvamNetworkError,
    SarvamRateLimitError,
    SarvamServiceError,
    SarvamValidationError,
    get_ai_status,
    get_sarvam_client,
    is_sarvam_configured,
)
from backend.services.speech_service import transcribe_audio
from backend.services.tts_service import generate_speech

__all__ = [
    "SarvamAuthError",
    "SarvamConfigError",
    "SarvamInvalidResponseError",
    "SarvamNetworkError",
    "SarvamRateLimitError",
    "SarvamServiceError",
    "SarvamValidationError",
    "evaluate_answer",
    "generate_explanation",
    "generate_feedback",
    "generate_questions",
    "generate_speech",
    "get_ai_status",
    "get_sarvam_client",
    "is_sarvam_configured",
    "transcribe_audio",
]
