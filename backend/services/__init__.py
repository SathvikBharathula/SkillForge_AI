"""Service layer package for SkillForge AI business logic and Sarvam AI integrations."""

from backend.services.document_service import (
    delete_material_record,
    extract_pdf_pages,
    retrieve_relevant_context,
    save_uploaded_material,
)
from backend.services.document_understanding_service import analyze_material
from backend.services.learning_service import (
    compute_user_progress,
    create_and_save_roadmap,
    evaluate_topic_answer,
    explain_topic_with_material,
    generate_learning_roadmap,
    generate_topic_questions,
    mark_topic_completed,
)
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
    "analyze_material",
    "compute_user_progress",
    "create_and_save_roadmap",
    "delete_material_record",
    "evaluate_answer",
    "evaluate_topic_answer",
    "explain_topic_with_material",
    "extract_pdf_pages",
    "generate_explanation",
    "generate_feedback",
    "generate_learning_roadmap",
    "generate_questions",
    "generate_speech",
    "generate_topic_questions",
    "get_ai_status",
    "get_sarvam_client",
    "is_sarvam_configured",
    "mark_topic_completed",
    "retrieve_relevant_context",
    "save_uploaded_material",
    "transcribe_audio",
]
