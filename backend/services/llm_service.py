"""Sarvam 105B LLM service built on the documented V2 Chat Completions API."""

from __future__ import annotations

import json
import re
from typing import Any

from backend.services.prompt_service import (
    build_evaluation_messages,
    build_explanation_messages,
    build_feedback_messages,
    build_questions_messages,
)
from backend.services.sarvam_client import (
    SarvamInvalidResponseError,
    SarvamValidationError,
    get_sarvam_client,
    get_sarvam_config,
    map_sarvam_exception,
)

ALLOWED_DIFFICULTIES = frozenset({"easy", "medium", "hard"})
MIN_QUESTION_COUNT = 1
MAX_QUESTION_COUNT = 10
MAX_TOPIC_LENGTH = 200
MAX_CONTEXT_LENGTH = 8000
MAX_QUESTION_LENGTH = 1000
MAX_ANSWER_LENGTH = 5000
MAX_LANGUAGE_LENGTH = 32
MAX_CONCEPTS_COUNT = 20

RUBRIC_WEIGHTS: dict[str, float] = {
    "correctness_score": 0.40,
    "concept_coverage_score": 0.30,
    "technical_accuracy_score": 0.20,
    "clarity_score": 0.10,
}

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)


def _clean_text(value: Any, *, field_name: str, max_length: int, required: bool = True) -> str:
    if value is None:
        if required:
            raise SarvamValidationError(f"{field_name} is required.")
        return ""
    if not isinstance(value, str):
        raise SarvamValidationError(f"{field_name} must be a string.")
    cleaned = value.strip()
    if required and not cleaned:
        raise SarvamValidationError(f"{field_name} is required.")
    if len(cleaned) > max_length:
        raise SarvamValidationError(f"{field_name} must be at most {max_length} characters.")
    return cleaned


def _clean_string_list(value: Any, *, field_name: str, max_items: int = MAX_CONCEPTS_COUNT) -> list[str]:
    if not isinstance(value, list):
        raise SarvamValidationError(f"{field_name} must be a list of strings.")
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise SarvamValidationError(f"{field_name} must contain only strings.")
        stripped = item.strip()
        if stripped:
            cleaned.append(stripped)
    if not cleaned:
        raise SarvamValidationError(f"{field_name} must include at least one non-empty item.")
    if len(cleaned) > max_items:
        raise SarvamValidationError(f"{field_name} must contain at most {max_items} items.")
    return cleaned


def _call_chat_completions_v2(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.3,
    max_tokens: int = 1600,
    expect_json: bool = False,
) -> str:
    """Execute a V2 Chat Completions call using the official Sarvam AI SDK."""
    cfg = get_sarvam_config()
    client = get_sarvam_client()

    kwargs: dict[str, Any] = {
        "model": cfg["chat_model"],
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }
    if expect_json:
        kwargs["response_format"] = {"type": "json_object"}

    try:
        response = client.chat.completions_v2(**kwargs)
    except Exception as exc:
        raise map_sarvam_exception(exc, api_key=cfg["api_key"]) from exc

    return _extract_message_content(response)


def _extract_message_content(response: Any) -> str:
    """Safely extract assistant message text from a V2 chat completion response."""
    choices = getattr(response, "choices", None)
    if choices is None and isinstance(response, dict):
        choices = response.get("choices")

    if not choices or not isinstance(choices, (list, tuple)):
        raise SarvamInvalidResponseError("Sarvam AI returned no completion choices.")

    first = choices[0]
    message = getattr(first, "message", None)
    if message is None and isinstance(first, dict):
        message = first.get("message")

    content = getattr(message, "content", None)
    if content is None and isinstance(message, dict):
        content = message.get("content")

    if not isinstance(content, str) or not content.strip():
        raise SarvamInvalidResponseError("Sarvam AI returned an empty response message.")

    return content.strip()


def _parse_json_object(raw_text: str) -> dict[str, Any]:
    """Parse a JSON object strictly, stripping optional outer markdown code fences."""
    candidate = raw_text.strip()
    fence_match = _CODE_FENCE_RE.match(candidate)
    if fence_match:
        candidate = fence_match.group(1).strip()

    try:
        parsed = json.loads(candidate)
    except (json.JSONDecodeError, TypeError) as exc:
        raise SarvamInvalidResponseError(
            "Sarvam AI returned malformed JSON that could not be parsed."
        ) from exc

    if not isinstance(parsed, dict):
        raise SarvamInvalidResponseError(
            "Sarvam AI returned an unexpected JSON structure."
        )
    return parsed


def _require_non_empty_str(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise SarvamInvalidResponseError(
            f"Sarvam AI response is missing required text field '{key}'."
        )
    return value.strip()


def _require_str_list(
    data: dict[str, Any],
    key: str,
    *,
    allow_empty: bool = False,
) -> list[str]:
    value = data.get(key)
    if not isinstance(value, list):
        raise SarvamInvalidResponseError(
            f"Sarvam AI response is missing required list field '{key}'."
        )
    items = [item.strip() for item in value if isinstance(item, str) and item.strip()]
    if not allow_empty and not items:
        raise SarvamInvalidResponseError(
            f"Sarvam AI response field '{key}' must contain at least one item."
        )
    return items


def _parse_score(data: dict[str, Any], key: str) -> int:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SarvamInvalidResponseError(
            f"Sarvam AI response is missing valid numeric score '{key}'."
        )
    numeric = int(round(value))
    if numeric < 0 or numeric > 100:
        raise SarvamInvalidResponseError(
            f"Sarvam AI returned out-of-range score for '{key}'."
        )
    return numeric


def generate_explanation(
    topic: str,
    context: str = "",
    language: str = "en-IN",
) -> dict[str, Any]:
    """Generate a structured multi-level explanation for a learning topic."""
    clean_topic = _clean_text(topic, field_name="topic", max_length=MAX_TOPIC_LENGTH)
    clean_context = _clean_text(
        context, field_name="context", max_length=MAX_CONTEXT_LENGTH, required=False
    )
    clean_language = _clean_text(
        language, field_name="language", max_length=MAX_LANGUAGE_LENGTH, required=False
    ) or "en-IN"

    messages = build_explanation_messages(clean_topic, clean_context, clean_language)
    raw = _call_chat_completions_v2(messages, temperature=0.35, max_tokens=1600, expect_json=True)
    parsed = _parse_json_object(raw)

    return {
        "topic": clean_topic,
        "language": clean_language,
        "simple_explanation": _require_non_empty_str(parsed, "simple_explanation"),
        "technical_explanation": _require_non_empty_str(parsed, "technical_explanation"),
        "practical_example": _require_non_empty_str(parsed, "practical_example"),
        "important_concepts": _require_str_list(parsed, "important_concepts"),
        "short_recap": _require_non_empty_str(parsed, "short_recap"),
    }


def generate_questions(
    topic: str,
    difficulty: str = "medium",
    count: int = 3,
    context: str = "",
) -> dict[str, Any]:
    """Generate structured technical interview questions for a topic."""
    clean_topic = _clean_text(topic, field_name="topic", max_length=MAX_TOPIC_LENGTH)
    clean_difficulty = _clean_text(
        difficulty, field_name="difficulty", max_length=20, required=False
    ).lower() or "medium"
    if clean_difficulty not in ALLOWED_DIFFICULTIES:
        raise SarvamValidationError("difficulty must be one of: easy, medium, hard.")

    if isinstance(count, bool) or not isinstance(count, int):
        raise SarvamValidationError("count must be an integer.")
    if count < MIN_QUESTION_COUNT or count > MAX_QUESTION_COUNT:
        raise SarvamValidationError(
            f"count must be between {MIN_QUESTION_COUNT} and {MAX_QUESTION_COUNT}."
        )

    clean_context = _clean_text(
        context, field_name="context", max_length=MAX_CONTEXT_LENGTH, required=False
    )

    messages = build_questions_messages(clean_topic, clean_difficulty, count, clean_context)
    raw = _call_chat_completions_v2(messages, temperature=0.4, max_tokens=2048, expect_json=True)
    parsed = _parse_json_object(raw)

    raw_questions = parsed.get("questions")
    if not isinstance(raw_questions, list) or not raw_questions:
        raise SarvamInvalidResponseError(
            "Sarvam AI response did not include a valid 'questions' list."
        )

    validated_questions: list[dict[str, Any]] = []
    for item in raw_questions:
        if not isinstance(item, dict):
            raise SarvamInvalidResponseError("Sarvam AI returned a malformed question item.")
        q_difficulty = str(item.get("difficulty") or clean_difficulty).strip().lower()
        if q_difficulty not in ALLOWED_DIFFICULTIES:
            q_difficulty = clean_difficulty
        validated_questions.append(
            {
                "question": _require_non_empty_str(item, "question"),
                "expected_concepts": _require_str_list(item, "expected_concepts"),
                "difficulty": q_difficulty,
                "reference_points": _require_str_list(item, "reference_points"),
            }
        )

    return {
        "topic": clean_topic,
        "difficulty": clean_difficulty,
        "count": len(validated_questions),
        "questions": validated_questions,
    }


def evaluate_answer(
    question: str,
    expected_concepts: list[str],
    student_answer: str,
    language: str = "en-IN",
) -> dict[str, Any]:
    """Evaluate a student's answer using a transparent multilingual rubric.

    Supports natural code-mixed Telugu-English answers and computes overall_score
    deterministically from weighted rubric sub-scores.
    """
    clean_question = _clean_text(question, field_name="question", max_length=MAX_QUESTION_LENGTH)
    clean_concepts = _clean_string_list(expected_concepts, field_name="expected_concepts")
    clean_answer = _clean_text(
        student_answer, field_name="student_answer", max_length=MAX_ANSWER_LENGTH
    )
    clean_language = _clean_text(
        language, field_name="language", max_length=MAX_LANGUAGE_LENGTH, required=False
    ) or "en-IN"

    messages = build_evaluation_messages(
        clean_question, clean_concepts, clean_answer, clean_language
    )
    raw = _call_chat_completions_v2(messages, temperature=0.15, max_tokens=1600, expect_json=True)
    parsed = _parse_json_object(raw)

    correctness_score = _parse_score(parsed, "correctness_score")
    concept_coverage_score = _parse_score(parsed, "concept_coverage_score")
    technical_accuracy_score = _parse_score(parsed, "technical_accuracy_score")
    clarity_score = _parse_score(parsed, "clarity_score")

    # Compute weighted score transparently on the server instead of trusting model arithmetic.
    computed_overall = int(
        round(
            correctness_score * RUBRIC_WEIGHTS["correctness_score"]
            + concept_coverage_score * RUBRIC_WEIGHTS["concept_coverage_score"]
            + technical_accuracy_score * RUBRIC_WEIGHTS["technical_accuracy_score"]
            + clarity_score * RUBRIC_WEIGHTS["clarity_score"]
        )
    )

    return {
        "language": clean_language,
        "correctness_score": correctness_score,
        "concept_coverage_score": concept_coverage_score,
        "concept_coverage": _require_non_empty_str(parsed, "concept_coverage"),
        "missing_concepts": _require_str_list(parsed, "missing_concepts", allow_empty=True),
        "technical_accuracy_score": technical_accuracy_score,
        "technical_accuracy": _require_non_empty_str(parsed, "technical_accuracy"),
        "clarity_score": clarity_score,
        "clarity": _require_non_empty_str(parsed, "clarity"),
        "improvement_suggestions": _require_str_list(parsed, "improvement_suggestions"),
        "overall_score": computed_overall,
        "rubric_weights": dict(RUBRIC_WEIGHTS),
    }


def generate_feedback(
    evaluation: dict[str, Any],
    language: str = "en-IN",
) -> str:
    """Generate encouraging, specific coaching feedback from a structured evaluation."""
    if not isinstance(evaluation, dict):
        raise SarvamValidationError("evaluation must be a JSON object.")

    clean_language = _clean_text(
        language, field_name="language", max_length=MAX_LANGUAGE_LENGTH, required=False
    ) or "en-IN"

    messages = build_feedback_messages(evaluation, clean_language)
    return _call_chat_completions_v2(messages, temperature=0.45, max_tokens=600, expect_json=False)
