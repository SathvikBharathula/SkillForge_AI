"""Sarvam 105B LLM service built on the documented V2 Chat Completions API."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from flask import current_app, has_app_context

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
    sanitize_error_text,
)

logger = logging.getLogger(__name__)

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

_CODE_FENCE_BLOCK_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)
_MAX_DIAGNOSTIC_CHARS = 240


def _log_parse_diagnostic(
    reason: str,
    raw_text: str,
    *,
    finish_reason: str | None = None,
    api_key: str = "",
) -> None:
    """Record a safe, truncated server-side diagnostic without leaking secrets."""
    sanitized = sanitize_error_text(raw_text, api_key)
    compact = sanitized.replace("\r", "\\r").replace("\n", "\\n")
    if len(compact) > _MAX_DIAGNOSTIC_CHARS:
        compact = compact[:_MAX_DIAGNOSTIC_CHARS] + "..."

    active_logger = current_app.logger if has_app_context() else logger
    active_logger.warning(
        "Sarvam LLM JSON diagnostic | reason=%s finish_reason=%s length=%d preview=%r",
        reason,
        finish_reason or "unknown",
        len(raw_text or ""),
        compact,
    )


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


def _call_chat_completions_v2_with_meta(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.3,
    max_tokens: int = 1600,
    expect_json: bool = False,
    reasoning_effort: str | None = None,
) -> dict[str, Any]:
    """Execute a V2 Chat Completions call and return content plus finish_reason."""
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
    if reasoning_effort is not None:
        kwargs["reasoning_effort"] = reasoning_effort

    try:
        response = client.chat.completions_v2(**kwargs)
    except Exception as exc:
        raise map_sarvam_exception(exc, api_key=cfg["api_key"]) from exc

    return _extract_message_with_meta(response, api_key=cfg["api_key"])


def _call_chat_completions_v2(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.3,
    max_tokens: int = 1600,
    expect_json: bool = False,
    reasoning_effort: str | None = None,
) -> str:
    """Execute a V2 Chat Completions call using the official Sarvam AI SDK."""
    meta = _call_chat_completions_v2_with_meta(
        messages,
        temperature=temperature,
        max_tokens=max_tokens,
        expect_json=expect_json,
        reasoning_effort=reasoning_effort,
    )
    return str(meta["content"])


def _extract_message_with_meta(response: Any, *, api_key: str = "") -> dict[str, Any]:
    """Safely extract assistant message text and finish_reason from a V2 response."""
    choices = getattr(response, "choices", None)
    if choices is None and isinstance(response, dict):
        choices = response.get("choices")

    if not choices or not isinstance(choices, (list, tuple)):
        _log_parse_diagnostic("no_choices", "", api_key=api_key)
        raise SarvamInvalidResponseError(
            "Sarvam AI returned no completion choices.",
            code="sarvam_empty_response",
        )

    first = choices[0]
    finish_reason = getattr(first, "finish_reason", None)
    if finish_reason is None and isinstance(first, dict):
        finish_reason = first.get("finish_reason")
    finish_reason_str = str(finish_reason).strip().lower() if finish_reason else None

    message = getattr(first, "message", None)
    if message is None and isinstance(first, dict):
        message = first.get("message")

    content = getattr(message, "content", None)
    if content is None and isinstance(message, dict):
        content = message.get("content")

    if not isinstance(content, str) or not content.strip():
        if finish_reason_str == "length":
            _log_parse_diagnostic(
                "empty_truncated", "", finish_reason=finish_reason_str, api_key=api_key
            )
            raise SarvamInvalidResponseError(
                "Sarvam AI exhausted its output token limit before returning a response. Please try again.",
                code="sarvam_truncated_response",
            )
        _log_parse_diagnostic(
            "empty_content", "", finish_reason=finish_reason_str, api_key=api_key
        )
        raise SarvamInvalidResponseError(
            "Sarvam AI returned an empty response message.",
            code="sarvam_empty_response",
        )

    return {"content": content.strip(), "finish_reason": finish_reason_str}


def _extract_message_content(response: Any) -> str:
    """Safely extract assistant message text from a V2 chat completion response."""
    return str(_extract_message_with_meta(response)["content"])


def _try_decode_json_object(text: str) -> dict[str, Any] | None:
    """Attempt direct JSON decoding, then scan for the first embedded JSON object."""
    cleaned = text.lstrip("\ufeff").strip()
    if not cleaned:
        return None

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except (json.JSONDecodeError, TypeError):
        pass

    # Scan for an embedded JSON object surrounded by leading/trailing prose.
    decoder = json.JSONDecoder()
    pos = cleaned.find("{")
    while pos != -1:
        try:
            obj, _end = decoder.raw_decode(cleaned, pos)
            if isinstance(obj, dict):
                return obj
        except (json.JSONDecodeError, ValueError):
            pass
        pos = cleaned.find("{", pos + 1)

    return None


def _parse_json_object(
    raw_text: str,
    *,
    finish_reason: str | None = None,
    api_key: str = "",
) -> dict[str, Any]:
    """Robustly extract and parse a JSON object from raw LLM output.

    Handles plain JSON, Markdown code fences (even surrounded by prose),
    leading/trailing explanatory text, BOM, and formatting variations.
    """
    if not isinstance(raw_text, str) or not raw_text.strip():
        _log_parse_diagnostic(
            "empty_raw_json", str(raw_text or ""), finish_reason=finish_reason, api_key=api_key
        )
        raise SarvamInvalidResponseError(
            "Sarvam AI returned an empty response where JSON was expected.",
            code="sarvam_empty_response",
        )

    cleaned = raw_text.lstrip("\ufeff").strip()

    # 1. Try direct parse or embedded JSON object in full text.
    # 2. Also inspect any Markdown code fence blocks specifically.
    candidates: list[str] = [cleaned]
    for match in _CODE_FENCE_BLOCK_RE.finditer(cleaned):
        block = match.group(1).strip()
        if block:
            candidates.insert(0, block)

    for candidate in candidates:
        parsed = _try_decode_json_object(candidate)
        if parsed is not None:
            return parsed

    # Distinguish pure non-dict JSON (e.g. a top-level list) from malformed/truncated JSON.
    try:
        top_value = json.loads(cleaned)
    except (json.JSONDecodeError, TypeError):
        top_value = None

    if top_value is not None and not isinstance(top_value, dict):
        _log_parse_diagnostic(
            "non_object_json", cleaned, finish_reason=finish_reason, api_key=api_key
        )
        raise SarvamInvalidResponseError(
            "Sarvam AI returned an unexpected JSON structure.",
            code="sarvam_invalid_response",
        )

    if finish_reason == "length":
        _log_parse_diagnostic(
            "truncated_json", cleaned, finish_reason=finish_reason, api_key=api_key
        )
        raise SarvamInvalidResponseError(
            "Sarvam AI returned a truncated JSON response that could not be parsed. Please try again.",
            code="sarvam_truncated_response",
        )

    _log_parse_diagnostic(
        "malformed_json", cleaned, finish_reason=finish_reason, api_key=api_key
    )
    raise SarvamInvalidResponseError(
        "Sarvam AI returned malformed JSON that could not be parsed.",
        code="sarvam_invalid_response",
    )


def _call_json_chat_v2(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.2,
    max_tokens: int = 4096,
    reasoning_effort: str | None = "none",
    allow_repair_retry: bool = True,
) -> dict[str, Any]:
    """Call Sarvam V2 chat completions expecting JSON, with at most ONE controlled retry."""
    cfg = get_sarvam_config()
    meta = _call_chat_completions_v2_with_meta(
        messages,
        temperature=temperature,
        max_tokens=max_tokens,
        expect_json=True,
        reasoning_effort=reasoning_effort,
    )
    try:
        return _parse_json_object(
            meta["content"],
            finish_reason=meta["finish_reason"],
            api_key=cfg["api_key"],
        )
    except SarvamInvalidResponseError as first_err:
        if not allow_repair_retry:
            raise

        retry_max_tokens = max(max_tokens, 4096)
        if first_err.code == "sarvam_truncated_response":
            # Re-request a more concise response grounded in the original messages.
            retry_messages = list(messages) + [
                {
                    "role": "user",
                    "content": (
                        "Your previous response was truncated before the JSON closed. "
                        "Return a concise, complete, strictly valid JSON object matching the "
                        "requested schema. Keep summaries brief so the entire JSON fits. "
                        "Do not include markdown fences or text outside the JSON."
                    ),
                }
            ]
        else:
            retry_messages = [
                {
                    "role": "system",
                    "content": (
                        "You fix malformed JSON without inventing new facts or content. "
                        "Return ONLY a single valid JSON object with no markdown fences and no "
                        "explanatory text before or after the JSON."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        "Convert the draft below into a single valid JSON object matching the "
                        "exact requested keys:\n\n"
                        f"{meta['content']}"
                    ),
                },
            ]

        retry_meta = _call_chat_completions_v2_with_meta(
            retry_messages,
            temperature=0.0,
            max_tokens=retry_max_tokens,
            expect_json=True,
            reasoning_effort="none",
        )
        return _parse_json_object(
            retry_meta["content"],
            finish_reason=retry_meta["finish_reason"],
            api_key=cfg["api_key"],
        )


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
    parsed = _call_json_chat_v2(
        messages,
        temperature=0.35,
        max_tokens=2048,
        reasoning_effort="none",
        allow_repair_retry=True,
    )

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
    parsed = _call_json_chat_v2(
        messages,
        temperature=0.4,
        max_tokens=2048,
        reasoning_effort="none",
        allow_repair_retry=True,
    )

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


def _coerce_eval_text(data: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    """Extract a meaningful non-empty string from supported field aliases/shapes."""
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, list):
            items = [str(item).strip() for item in value if isinstance(item, str) and item.strip()]
            if items:
                return f"Covered: {', '.join(items)}."
        if isinstance(value, dict):
            summary = value.get("summary") or value.get("description") or value.get("assessment")
            if isinstance(summary, str) and summary.strip():
                return summary.strip()
            covered = value.get("covered") or value.get("covered_concepts") or value.get("concepts_covered")
            if isinstance(covered, list):
                items = [str(item).strip() for item in covered if isinstance(item, str) and item.strip()]
                if items:
                    return f"Covered: {', '.join(items)}."
    return None


def _coerce_eval_list(
    data: dict[str, Any],
    keys: tuple[str, ...],
    *,
    allow_empty: bool = False,
) -> list[str] | None:
    for key in keys:
        if key not in data:
            continue
        value = data.get(key)
        if isinstance(value, list):
            items = [item.strip() for item in value if isinstance(item, str) and item.strip()]
            if items or allow_empty:
                return items
        elif isinstance(value, str):
            parts = [part.strip() for part in re.split(r"[,;\n]+", value) if part.strip()]
            if parts or allow_empty:
                return parts
    return [] if allow_empty else None


def _coerce_eval_score(data: dict[str, Any], keys: tuple[str, ...], label: str) -> int:
    for key in keys:
        value = data.get(key)
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, (int, float)):
            numeric = int(round(value))
            if 0 <= numeric <= 100:
                return numeric
            raise SarvamInvalidResponseError(
                f"Sarvam AI returned out-of-range score for '{label}'."
            )
    raise SarvamInvalidResponseError(
        f"Sarvam AI response is missing valid numeric score '{label}'."
    )


def _validate_evaluation_payload(parsed: dict[str, Any], clean_language: str) -> dict[str, Any]:
    """Validate and normalize an evaluation JSON object without inventing coverage."""
    correctness_score = _coerce_eval_score(
        parsed, ("correctness_score", "correctness_rating"), "correctness_score"
    )
    concept_coverage_score = _coerce_eval_score(
        parsed, ("concept_coverage_score", "coverage_score"), "concept_coverage_score"
    )
    technical_accuracy_score = _coerce_eval_score(
        parsed, ("technical_accuracy_score", "accuracy_score"), "technical_accuracy_score"
    )
    clarity_score = _coerce_eval_score(
        parsed, ("clarity_score",), "clarity_score"
    )

    concept_coverage = _coerce_eval_text(
        parsed,
        ("concept_coverage", "covered_concepts", "concepts_covered", "coverage_summary", "coverage"),
    )
    if not concept_coverage:
        _log_parse_diagnostic(
            "missing_concept_coverage",
            json.dumps(list(parsed.keys())),
            finish_reason="stop",
        )
        raise SarvamInvalidResponseError(
            "Sarvam AI response is missing required text field 'concept_coverage'."
        )

    technical_accuracy = _coerce_eval_text(
        parsed, ("technical_accuracy", "accuracy", "technical_feedback", "accuracy_summary")
    )
    if not technical_accuracy:
        raise SarvamInvalidResponseError(
            "Sarvam AI response is missing required text field 'technical_accuracy'."
        )

    clarity = _coerce_eval_text(parsed, ("clarity", "clarity_summary", "clarity_feedback"))
    if not clarity:
        raise SarvamInvalidResponseError(
            "Sarvam AI response is missing required text field 'clarity'."
        )

    missing_concepts = _coerce_eval_list(
        parsed, ("missing_concepts", "missed_concepts", "gaps"), allow_empty=True
    ) or []
    suggestions = _coerce_eval_list(
        parsed,
        ("improvement_suggestions", "improvements", "suggestions", "recommendations"),
        allow_empty=False,
    )
    if not suggestions:
        raise SarvamInvalidResponseError(
            "Sarvam AI response is missing required list field 'improvement_suggestions'."
        )

    correctness_text = (
        _coerce_eval_text(parsed, ("correctness", "correctness_summary")) or technical_accuracy
    )
    strengths = _coerce_eval_list(parsed, ("strengths", "strong_points"), allow_empty=True) or []
    feedback_summary = _coerce_eval_text(parsed, ("feedback", "summary", "overall_feedback")) or ""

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
        "correctness": correctness_text,
        "concept_coverage_score": concept_coverage_score,
        "concept_coverage": concept_coverage,
        "missing_concepts": missing_concepts,
        "technical_accuracy_score": technical_accuracy_score,
        "technical_accuracy": technical_accuracy,
        "clarity_score": clarity_score,
        "clarity": clarity,
        "strengths": strengths,
        "improvement_suggestions": suggestions,
        "improvements": list(suggestions),
        "feedback": feedback_summary,
        "overall_score": computed_overall,
        "score": computed_overall,
        "rubric_weights": dict(RUBRIC_WEIGHTS),
    }


def evaluate_answer(
    question: str,
    expected_concepts: list[str],
    student_answer: str,
    language: str = "en-IN",
    *,
    topic_title: str = "",
    topic_subtopics: list[str] | None = None,
) -> dict[str, Any]:
    """Evaluate a student's answer using a transparent multilingual rubric.

    Supports natural code-mixed Telugu-English answers and computes overall_score
    deterministically from weighted rubric sub-scores. Uses at most one controlled
    retry if JSON parsing fails or required fields (like concept_coverage) are absent.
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
        clean_question,
        clean_concepts,
        clean_answer,
        clean_language,
        topic_title=topic_title,
        topic_subtopics=topic_subtopics,
    )
    parsed = _call_json_chat_v2(
        messages,
        temperature=0.15,
        max_tokens=2048,
        reasoning_effort="none",
        allow_repair_retry=True,
    )
    try:
        return _validate_evaluation_payload(parsed, clean_language)
    except SarvamInvalidResponseError as schema_err:
        # Controlled single retry explicitly naming the missing evaluation contract field.
        retry_messages = list(messages) + [
            {
                "role": "user",
                "content": (
                    f"Your previous JSON failed validation: {schema_err.message} "
                    "Return a complete valid JSON object containing ALL required keys: "
                    "correctness_score, correctness, concept_coverage_score, concept_coverage "
                    "(non-empty text stating which expected concepts were genuinely explained), "
                    "missing_concepts, technical_accuracy_score, technical_accuracy, "
                    "clarity_score, clarity, strengths, improvement_suggestions, feedback, overall_score. "
                    "Do not claim concepts were covered without evidence in the student's answer."
                ),
            }
        ]
        retry_parsed = _call_json_chat_v2(
            retry_messages,
            temperature=0.0,
            max_tokens=2048,
            reasoning_effort="none",
            allow_repair_retry=False,
        )
        return _validate_evaluation_payload(retry_parsed, clean_language)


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
