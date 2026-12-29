"""Learning Engine service: roadmaps, grounded explanations, assessments, and progress."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from flask import current_app, has_app_context
from sqlalchemy import func

from backend.extensions import db
from backend.models.learning import (
    Assessment,
    AssessmentResult,
    LearningMaterial,
    LearningModule,
    LearningProgress,
    LearningRoadmap,
    LearningTopic,
)
from backend.services.document_service import retrieve_relevant_context
from backend.services.llm_service import (
    ALLOWED_DIFFICULTIES,
    _call_json_chat_v2,
    evaluate_answer,
    generate_explanation,
    generate_feedback,
    generate_questions,
)
from backend.services.sarvam_client import (
    SarvamAuthError,
    SarvamConfigError,
    SarvamInvalidResponseError,
    SarvamRateLimitError,
    SarvamValidationError,
)

logger = logging.getLogger(__name__)

_ROADMAP_WRAPPER_KEYS = ("roadmap", "learning_roadmap", "study_plan", "plan", "result", "data")
_MODULE_LIST_KEYS = ("modules", "learning_modules", "units", "chapters", "sections", "study_modules")
_MODULE_TITLE_KEYS = ("title", "name", "heading", "module_title", "unit_title", "chapter_title")
_TOPIC_LIST_KEYS = ("topics", "lessons", "items", "subtopics", "concepts")
_DIFFICULTY_MINUTES = {"easy": 15, "medium": 25, "hard": 35}


def _log_roadmap_diagnostic(
    reason: str,
    raw: dict[str, Any] | None = None,
    *,
    module_count: int = 0,
    chapter_count: int = 0,
) -> None:
    keys = sorted(str(k) for k in raw.keys())[:25] if isinstance(raw, dict) else []
    active_logger = current_app.logger if has_app_context() else logger
    active_logger.warning(
        "Roadmap diagnostic | reason=%s chapters=%d modules=%d keys=%s",
        reason,
        chapter_count,
        module_count,
        keys,
    )


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _clean_required(value: Any, field_name: str, max_len: int = 500) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SarvamValidationError(f"{field_name} is required.")
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise SarvamValidationError(f"{field_name} must be at most {max_len} characters.")
    return cleaned


def _clean_str_list(value: Any, *, limit: int = 12) -> list[str]:
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for item in value:
        if isinstance(item, str):
            stripped = item.strip()
            if stripped and stripped not in result:
                result.append(stripped)
        if len(result) >= limit:
            break
    return result


def _parse_positive_minutes(value: Any, default: int = 30) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return max(5, min(600, int(round(value))))
    return default


def _extract_roadmap_title(obj: dict[str, Any]) -> str:
    for key in _MODULE_TITLE_KEYS:
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()[:200]
    return ""


def _unwrap_roadmap_dict(raw: dict[str, Any]) -> dict[str, Any]:
    current = raw
    for _ in range(2):
        if any(isinstance(current.get(k), list) for k in _MODULE_LIST_KEYS):
            return current
        unwrapped = None
        for wkey in _ROADMAP_WRAPPER_KEYS:
            candidate = current.get(wkey)
            if isinstance(candidate, dict):
                unwrapped = candidate
                break
        if unwrapped is None:
            return current
        current = unwrapped
    return current


def _extract_raw_modules(data: dict[str, Any]) -> list[Any]:
    for key in _MODULE_LIST_KEYS:
        val = data.get(key)
        if isinstance(val, list) and val:
            return val
    return []


def _difficulty_rank(difficulty: str) -> int:
    return {"easy": 1, "medium": 2, "hard": 3}.get(difficulty, 2)


def _compact_structure_for_prompt(document_structure: dict[str, Any]) -> dict[str, Any]:
    """Build a concise prompt view of document_structure so large PDFs fit comfortably."""
    compact_chapters: list[dict[str, Any]] = []
    for ch in (document_structure.get("chapters") or [])[:20]:
        if not isinstance(ch, dict):
            continue
        topics_view: list[dict[str, Any]] = []
        for t in (ch.get("topics") or [])[:25]:
            if not isinstance(t, dict):
                continue
            topics_view.append(
                {
                    "title": t.get("title", ""),
                    "subtopics": _clean_str_list(t.get("subtopics"), limit=6),
                    "concepts": _clean_str_list(t.get("important_concepts"), limit=6),
                    "prerequisites": _clean_str_list(t.get("prerequisites"), limit=4),
                    "difficulty": t.get("difficulty", "medium"),
                }
            )
        compact_chapters.append(
            {
                "title": ch.get("title", ""),
                "summary": str(ch.get("summary") or "")[:240],
                "topics": topics_view,
            }
        )
    return {
        "title": document_structure.get("title", "Study Material"),
        "subject": document_structure.get("subject", "General"),
        "prerequisites": _clean_str_list(document_structure.get("prerequisites"), limit=10),
        "suggested_learning_sequence": _clean_str_list(
            document_structure.get("suggested_learning_sequence"), limit=30
        ),
        "chapters": compact_chapters,
    }


def _build_roadmap_from_structure(
    document_structure: dict[str, Any],
    learning_goal: str,
    available_time: str,
    current_knowledge: str,
) -> dict[str, Any]:
    """Deterministically convert a verified document outline into a grounded roadmap."""
    title = str(document_structure.get("title") or "Study Material").strip()[:175]
    subject = str(document_structure.get("subject") or "General").strip()[:120]
    chapters = [c for c in (document_structure.get("chapters") or []) if isinstance(c, dict)]
    if not chapters:
        raise SarvamInvalidResponseError("Roadmap generation returned no learning modules.")

    seq_order = {
        str(name).strip().lower(): idx
        for idx, name in enumerate(document_structure.get("suggested_learning_sequence") or [])
        if isinstance(name, str) and name.strip()
    }
    knowledge_lower = current_knowledge.strip().lower()
    pace_factor = 1.2 if "begin" in knowledge_lower else (0.85 if "adv" in knowledge_lower else 1.0)
    doc_prereqs = _clean_str_list(document_structure.get("prerequisites"), limit=8)

    modules: list[dict[str, Any]] = []
    for m_idx, ch in enumerate(chapters, start=1):
        mod_title = _extract_roadmap_title(ch)
        if not mod_title:
            continue

        raw_topics = ch.get("topics") if isinstance(ch.get("topics"), list) else []
        ordered_topics = sorted(
            [t for t in raw_topics if isinstance(t, dict) or isinstance(t, str)],
            key=lambda item: seq_order.get(
                (_extract_roadmap_title(item) if isinstance(item, dict) else item).strip().lower(),
                10_000,
            ),
        )

        topics: list[dict[str, Any]] = []
        mod_prereqs: list[str] = list(doc_prereqs) if m_idx == 1 else []
        mod_objectives: list[str] = []

        for t_idx, raw_t in enumerate(ordered_topics, start=1):
            if isinstance(raw_t, str):
                t_title = raw_t.strip()[:200]
                if not t_title:
                    continue
                t_diff = "medium"
                subtopics: list[str] = []
                concepts: list[str] = []
                prereqs: list[str] = []
            else:
                t_title = _extract_roadmap_title(raw_t)
                if not t_title:
                    continue
                t_diff = str(raw_t.get("difficulty") or "medium").strip().lower()
                if t_diff not in ALLOWED_DIFFICULTIES:
                    t_diff = "medium"
                subtopics = _clean_str_list(raw_t.get("subtopics"), limit=10)
                concepts = _clean_str_list(raw_t.get("important_concepts"), limit=10)
                prereqs = _clean_str_list(raw_t.get("prerequisites"), limit=6)

            for p in prereqs:
                if p not in mod_prereqs:
                    mod_prereqs.append(p)
            combined_concepts = _clean_str_list(concepts + subtopics, limit=12)
            desc_parts: list[str] = []
            if subtopics:
                desc_parts.append(f"Subtopics: {', '.join(subtopics)}")
            if prereqs:
                desc_parts.append(f"Prerequisites: {', '.join(prereqs)}")
            est_mins = _parse_positive_minutes(
                _DIFFICULTY_MINUTES.get(t_diff, 25) * pace_factor, default=20
            )
            topics.append(
                {
                    "order_index": t_idx,
                    "title": t_title,
                    "description": ". ".join(desc_parts)[:600],
                    "key_concepts": combined_concepts,
                    "difficulty": t_diff,
                    "estimated_minutes": est_mins,
                }
            )
            if len(mod_objectives) < 6:
                mod_objectives.append(f"Master {t_title}")

        if not topics:
            topics.append(
                {
                    "order_index": 1,
                    "title": mod_title,
                    "description": str(ch.get("summary") or "").strip()[:600],
                    "key_concepts": _clean_str_list(document_structure.get("important_concepts"), limit=6),
                    "difficulty": "medium",
                    "estimated_minutes": _parse_positive_minutes(30 * pace_factor, default=30),
                }
            )
            mod_objectives.append(f"Understand {mod_title}")

        highest_diff = max((t["difficulty"] for t in topics), key=_difficulty_rank)
        total_minutes = sum(t["estimated_minutes"] for t in topics)

        modules.append(
            {
                "order_index": len(modules) + 1,
                "title": mod_title,
                "description": str(ch.get("summary") or "").strip()[:800],
                "prerequisites": _clean_str_list(mod_prereqs, limit=10),
                "objectives": _clean_str_list(mod_objectives, limit=10),
                "estimated_minutes": _parse_positive_minutes(total_minutes, default=30),
                "difficulty": highest_diff,
                "topics": topics,
            }
        )

    if not modules:
        raise SarvamInvalidResponseError("Roadmap generation returned no learning modules.")

    return {
        "title": f"{title} Roadmap"[:200],
        "subject": subject,
        "summary": (
            f"Structured {subject} roadmap grounded in your uploaded material "
            f"for goal '{learning_goal}' ({available_time}, {current_knowledge})."
        )[:800],
        "modules": modules,
    }


def _validate_roadmap_payload(
    raw: dict[str, Any],
    fallback_title: str,
    *,
    fallback_subject: str = "General",
    chapter_count: int = 0,
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        _log_roadmap_diagnostic("non_dict_roadmap", None, chapter_count=chapter_count)
        raise SarvamInvalidResponseError("Roadmap generation returned no learning modules.")

    data = _unwrap_roadmap_dict(raw)
    title = _extract_roadmap_title(data) or f"{fallback_title} Roadmap"
    subject = str(data.get("subject") or fallback_subject).strip()[:120] or fallback_subject
    summary = str(data.get("summary") or "").strip()[:800]
    raw_modules = _extract_raw_modules(data)

    if not raw_modules:
        _log_roadmap_diagnostic("missing_or_empty_modules", data, chapter_count=chapter_count)
        raise SarvamInvalidResponseError("Roadmap generation returned no learning modules.")

    modules: list[dict[str, Any]] = []
    for mod in raw_modules:
        if not isinstance(mod, dict):
            continue
        mod_title = _extract_roadmap_title(mod)
        if not mod_title:
            continue
        diff = str(mod.get("difficulty") or "medium").strip().lower()
        if diff not in ALLOWED_DIFFICULTIES:
            diff = "medium"

        raw_topics: list[Any] = []
        for t_key in _TOPIC_LIST_KEYS:
            candidate = mod.get(t_key)
            if isinstance(candidate, list) and candidate:
                raw_topics = candidate
                break

        topics: list[dict[str, Any]] = []
        for topic in raw_topics:
            if isinstance(topic, str):
                t_title = topic.strip()[:200]
                if not t_title:
                    continue
                topics.append(
                    {
                        "order_index": len(topics) + 1,
                        "title": t_title,
                        "description": "",
                        "key_concepts": [],
                        "difficulty": diff,
                        "estimated_minutes": 15,
                    }
                )
            elif isinstance(topic, dict):
                t_title = _extract_roadmap_title(topic)
                if not t_title:
                    continue
                t_diff = str(topic.get("difficulty") or diff).strip().lower()
                if t_diff not in ALLOWED_DIFFICULTIES:
                    t_diff = diff
                subtopics = _clean_str_list(topic.get("subtopics"), limit=10)
                concepts = _clean_str_list(
                    topic.get("key_concepts") or topic.get("important_concepts") or topic.get("concepts"),
                    limit=10,
                )
                desc = str(topic.get("description") or "").strip()
                if not desc and subtopics:
                    desc = f"Subtopics: {', '.join(subtopics)}"
                topics.append(
                    {
                        "order_index": len(topics) + 1,
                        "title": t_title,
                        "description": desc[:600],
                        "key_concepts": _clean_str_list(concepts + subtopics, limit=12),
                        "difficulty": t_diff,
                        "estimated_minutes": _parse_positive_minutes(
                            topic.get("estimated_minutes"), default=15
                        ),
                    }
                )

        if not topics:
            topics.append(
                {
                    "order_index": 1,
                    "title": mod_title,
                    "description": str(mod.get("description") or "").strip()[:600],
                    "key_concepts": _clean_str_list(mod.get("objectives"), limit=6),
                    "difficulty": diff,
                    "estimated_minutes": _parse_positive_minutes(
                        mod.get("estimated_minutes"), default=25
                    ),
                }
            )

        modules.append(
            {
                "order_index": len(modules) + 1,
                "title": mod_title,
                "description": str(mod.get("description") or mod.get("summary") or "").strip()[:800],
                "prerequisites": _clean_str_list(mod.get("prerequisites"), limit=10),
                "objectives": _clean_str_list(mod.get("objectives"), limit=10),
                "estimated_minutes": _parse_positive_minutes(
                    mod.get("estimated_minutes"), default=30
                ),
                "difficulty": diff,
                "topics": topics,
            }
        )

    if not modules:
        _log_roadmap_diagnostic(
            "no_valid_module_entries", data, module_count=0, chapter_count=chapter_count
        )
        raise SarvamInvalidResponseError("Roadmap generation produced no valid modules.")

    return {
        "title": title,
        "subject": subject,
        "summary": summary,
        "modules": modules,
    }


def generate_learning_roadmap(
    document_structure: dict[str, Any],
    learning_goal: str,
    available_time: str,
    current_knowledge: str,
) -> dict[str, Any]:
    """Generate a personalized ordered learning roadmap grounded in document structure."""
    if not isinstance(document_structure, dict) or not document_structure.get("chapters"):
        raise SarvamValidationError(
            "Document structure is missing. Process the PDF before generating a roadmap."
        )

    goal = _clean_required(learning_goal, "learning_goal", max_len=400)
    time_budget = _clean_required(available_time, "available_time", max_len=120)
    knowledge = _clean_required(current_knowledge, "current_knowledge", max_len=80)

    compact_doc = _compact_structure_for_prompt(document_structure)
    chapter_count = len(compact_doc["chapters"])
    fallback_title = str(document_structure.get("title") or "Study Material")
    fallback_subject = str(document_structure.get("subject") or "General")

    system_prompt = (
        "You are SkillForge AI, a senior curriculum designer. "
        "Convert the provided document_structure into an ordered learning roadmap. "
        "Use the document's units/chapters as modules and its real topics/subtopics as topics. "
        "Do NOT invent unrelated chapters or topics.\n"
        "Respond with a single valid JSON object (no markdown fences) with this exact shape:\n"
        "{\n"
        '  "title": "string",\n'
        '  "subject": "string",\n'
        '  "summary": "string",\n'
        '  "modules": [\n'
        "    {\n"
        '      "title": "string",\n'
        '      "description": "string",\n'
        '      "prerequisites": ["string"],\n'
        '      "objectives": ["string"],\n'
        '      "estimated_minutes": 45,\n'
        '      "difficulty": "easy | medium | hard",\n'
        '      "topics": [\n'
        "        {\n"
        '          "title": "string",\n'
        '          "description": "string",\n'
        '          "key_concepts": ["string"],\n'
        '          "difficulty": "easy | medium | hard",\n'
        '          "estimated_minutes": 15\n'
        "        }\n"
        "      ]\n"
        "    }\n"
        "  ]\n"
        "}"
    )

    user_prompt = json.dumps(
        {
            "learning_goal": goal,
            "available_time": time_budget,
            "current_knowledge": knowledge,
            "document_structure": compact_doc,
        },
        ensure_ascii=False,
    )

    try:
        parsed = _call_json_chat_v2(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.2,
            max_tokens=4096,
            reasoning_effort="none",
            allow_repair_retry=True,
        )
        return _validate_roadmap_payload(
            parsed,
            fallback_title,
            fallback_subject=fallback_subject,
            chapter_count=chapter_count,
        )
    except (SarvamConfigError, SarvamAuthError, SarvamRateLimitError):
        raise
    except SarvamInvalidResponseError:
        _log_roadmap_diagnostic(
            "llm_roadmap_fallback_to_structure",
            None,
            chapter_count=chapter_count,
        )
        return _build_roadmap_from_structure(
            document_structure, goal, time_budget, knowledge
        )


def create_and_save_roadmap(
    *,
    user_id: int,
    material: LearningMaterial,
    learning_goal: str,
    available_time: str,
    current_knowledge: str,
) -> LearningRoadmap:
    """Generate and persist a roadmap idempotently without creating duplicate modules/topics."""
    structure = material.get_structure()
    if not structure:
        raise SarvamValidationError(
            "This document has not been analyzed yet. Process the PDF first."
        )

    goal = _clean_required(learning_goal, "learning_goal", max_len=400)
    time_budget = _clean_required(available_time, "available_time", max_len=120)
    knowledge = _clean_required(current_knowledge, "current_knowledge", max_len=80)

    # Idempotency: return existing roadmap if one already exists with the same study parameters.
    existing = db.session.scalar(
        db.select(LearningRoadmap)
        .where(
            LearningRoadmap.user_id == user_id,
            LearningRoadmap.material_id == material.id,
        )
        .order_by(LearningRoadmap.created_at.desc())
    )
    if (
        existing is not None
        and existing.modules
        and existing.learning_goal.strip().lower() == goal.lower()
        and existing.available_time.strip().lower() == time_budget.lower()
        and existing.current_knowledge.strip().lower() == knowledge.lower()
    ):
        return existing

    plan = generate_learning_roadmap(
        document_structure=structure,
        learning_goal=goal,
        available_time=time_budget,
        current_knowledge=knowledge,
    )

    try:
        # Remove empty/stale duplicate roadmap for this material so retries never duplicate modules/topics.
        if existing is not None:
            db.session.delete(existing)
            db.session.flush()

        roadmap = LearningRoadmap(
            user_id=user_id,
            material_id=material.id,
            title=plan["title"],
            learning_goal=goal,
            available_time=time_budget,
            current_knowledge=knowledge,
            summary=plan["summary"],
        )
        db.session.add(roadmap)
        db.session.flush()

        for mod_data in plan["modules"]:
            module = LearningModule(
                user_id=user_id,
                material_id=material.id,
                roadmap_id=roadmap.id,
                title=mod_data["title"],
                description=mod_data["description"],
                prerequisites_json=json.dumps(mod_data["prerequisites"], ensure_ascii=False),
                objectives_json=json.dumps(mod_data["objectives"], ensure_ascii=False),
                estimated_minutes=mod_data["estimated_minutes"],
                difficulty=mod_data["difficulty"],
                order_index=mod_data["order_index"],
            )
            db.session.add(module)
            db.session.flush()

            for topic_data in mod_data["topics"]:
                topic = LearningTopic(
                    user_id=user_id,
                    material_id=material.id,
                    module_id=module.id,
                    title=topic_data["title"],
                    description=topic_data["description"],
                    key_concepts_json=json.dumps(topic_data["key_concepts"], ensure_ascii=False),
                    difficulty=topic_data["difficulty"],
                    estimated_minutes=topic_data["estimated_minutes"],
                    order_index=topic_data["order_index"],
                    status="not_started",
                )
                db.session.add(topic)

        db.session.commit()
        return roadmap
    except Exception:
        db.session.rollback()
        _log_roadmap_diagnostic("roadmap_persistence_failed", None, chapter_count=len(plan.get("modules") or []))
        raise


def _get_or_create_progress(topic: LearningTopic) -> LearningProgress:
    existing = db.session.scalar(
        db.select(LearningProgress).where(
            LearningProgress.user_id == topic.user_id,
            LearningProgress.topic_id == topic.id,
        )
    )
    if existing is not None:
        return existing

    progress = LearningProgress(
        user_id=topic.user_id,
        material_id=topic.material_id,
        module_id=topic.module_id,
        topic_id=topic.id,
        status="in_progress",
        completion_percent=0,
        attempts_count=0,
    )
    db.session.add(progress)
    return progress


def explain_topic_with_material(
    *,
    material: LearningMaterial,
    topic_title: str,
    topic_description: str = "",
    language: str = "en-IN",
    topic_record: LearningTopic | None = None,
) -> dict[str, Any]:
    """Generate a topic explanation grounded in the student's uploaded material."""
    clean_topic = _clean_required(topic_title, "topic", max_len=200)
    retrieval = retrieve_relevant_context(
        material.get_pages(),
        clean_topic,
        topic_description,
    )

    if retrieval["has_sufficient_context"]:
        grounded_context = (
            "PRIMARY SOURCE (uploaded study material excerpt). Base your explanation "
            "primarily on this excerpt. Do NOT fabricate page numbers or citations outside "
            f"pages {retrieval['matched_pages']}. Clearly note when you add brief general "
            "background beyond the excerpt.\n\n"
            f"{retrieval['context_text']}"
        )
        source_note = (
            f"Grounded in uploaded material ({material.original_filename}, "
            f"matched pages: {', '.join(str(p) for p in retrieval['matched_pages'])})."
        )
    else:
        grounded_context = (
            "IMPORTANT: The uploaded study material does NOT contain enough relevant content "
            "for this topic. Explicitly state in simple_explanation that the uploaded PDF did "
            "not provide sufficient detail, then offer a clearly labeled general explanation. "
            "Do NOT fabricate page references."
        )
        source_note = (
            "Your uploaded PDF does not contain enough information for this topic. "
            "The explanation below uses general subject knowledge rather than your document."
        )

    explanation = generate_explanation(
        topic=clean_topic,
        context=grounded_context,
        language=language,
    )
    explanation["material_id"] = material.id
    explanation["material_title"] = material.title
    explanation["matched_pages"] = retrieval["matched_pages"]
    explanation["has_sufficient_source"] = retrieval["has_sufficient_context"]
    explanation["source_note"] = source_note

    if topic_record is not None:
        try:
            progress = _get_or_create_progress(topic_record)
            if progress.status != "completed":
                progress.status = "in_progress"
                topic_record.status = "in_progress"
                progress.completion_percent = max(progress.completion_percent, 25)
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

    return explanation


def generate_topic_questions(
    *,
    topic: LearningTopic,
    material: LearningMaterial,
    difficulty: str = "medium",
    count: int = 3,
) -> Assessment:
    """Generate adaptive practice questions for a topic and persist an Assessment."""
    retrieval = retrieve_relevant_context(
        material.get_pages(),
        topic.title,
        topic.description or "",
        max_chars=3500,
    )
    context_text = retrieval["context_text"] or (topic.description or "")

    generated = generate_questions(
        topic=topic.title,
        difficulty=difficulty,
        count=count,
        context=context_text,
    )

    try:
        assessment = Assessment(
            user_id=topic.user_id,
            material_id=material.id,
            module_id=topic.module_id,
            topic_id=topic.id,
            difficulty=generated["difficulty"],
            mode="text",
            questions_json=json.dumps(generated["questions"], ensure_ascii=False),
        )
        db.session.add(assessment)

        progress = _get_or_create_progress(topic)
        if progress.status != "completed":
            progress.status = "in_progress"
            topic.status = "in_progress"
            progress.completion_percent = max(progress.completion_percent, 40)

        db.session.commit()
        return assessment
    except Exception:
        db.session.rollback()
        raise


def evaluate_topic_answer(
    *,
    topic: LearningTopic,
    assessment: Assessment | None,
    question_index: int = 0,
    question_text: str | None = None,
    expected_concepts: list[str] | None = None,
    student_answer: str,
    language: str = "en-IN",
    include_feedback: bool = True,
) -> AssessmentResult:
    """Evaluate a student's answer using the deterministic rubric and persist results."""
    clean_answer = _clean_required(student_answer, "student_answer", max_len=5000)

    if assessment is not None:
        questions = assessment.get_questions()
        if not isinstance(question_index, int) or question_index < 0 or question_index >= len(questions):
            raise SarvamValidationError("Invalid question_index for this assessment.")
        selected = questions[question_index]
        resolved_question = str(selected.get("question") or "").strip()
        resolved_concepts = _clean_str_list(selected.get("expected_concepts"), limit=15)
        if not resolved_concepts:
            resolved_concepts = [topic.title]
        target_assessment = assessment
    else:
        resolved_question = _clean_required(question_text, "question", max_len=1000)
        resolved_concepts = _clean_str_list(expected_concepts, limit=15)
        if not resolved_concepts:
            raise SarvamValidationError("expected_concepts must contain at least one concept.")
        target_assessment = Assessment(
            user_id=topic.user_id,
            material_id=topic.material_id,
            module_id=topic.module_id,
            topic_id=topic.id,
            difficulty=topic.difficulty,
            mode="text",
            questions_json=json.dumps(
                [
                    {
                        "question": resolved_question,
                        "expected_concepts": resolved_concepts,
                        "difficulty": topic.difficulty,
                        "reference_points": [],
                    }
                ],
                ensure_ascii=False,
            ),
        )
        db.session.add(target_assessment)
        db.session.flush()
        question_index = 0

    # Idempotency guard against accidental duplicate submissions of the exact same answer.
    if assessment is not None:
        existing_result = db.session.scalar(
            db.select(AssessmentResult)
            .where(
                AssessmentResult.user_id == topic.user_id,
                AssessmentResult.topic_id == topic.id,
                AssessmentResult.assessment_id == target_assessment.id,
                AssessmentResult.question_index == question_index,
                AssessmentResult.student_answer == clean_answer,
            )
            .order_by(AssessmentResult.created_at.desc())
        )
        if existing_result is not None:
            return existing_result

    topic_subtopics: list[str] = []
    try:
        loaded_concepts = json.loads(topic.key_concepts_json or "[]")
        if isinstance(loaded_concepts, list):
            topic_subtopics = [str(item).strip() for item in loaded_concepts if str(item).strip()]
    except (json.JSONDecodeError, TypeError):
        topic_subtopics = []

    evaluation = evaluate_answer(
        question=resolved_question,
        expected_concepts=resolved_concepts,
        student_answer=clean_answer,
        language=language,
        topic_title=topic.title,
        topic_subtopics=topic_subtopics,
    )
    feedback_text: str | None = None
    if include_feedback:
        try:
            feedback_text = generate_feedback(evaluation, language=language)
        except (SarvamConfigError, SarvamAuthError, SarvamRateLimitError):
            raise
        except Exception as exc:
            active_logger = current_app.logger if has_app_context() else logger
            active_logger.warning(
                "Feedback generation fallback triggered (%s)", type(exc).__name__
            )
            feedback_text = evaluation.get("feedback") or None

    try:
        result = AssessmentResult(
            user_id=topic.user_id,
            assessment_id=target_assessment.id,
            material_id=topic.material_id,
            module_id=topic.module_id,
            topic_id=topic.id,
            question_index=question_index,
            question_text=resolved_question,
            expected_concepts_json=json.dumps(resolved_concepts, ensure_ascii=False),
            student_answer=clean_answer,
            language=(language or "en-IN").strip()[:32] or "en-IN",
            correctness_score=evaluation["correctness_score"],
            concept_coverage_score=evaluation["concept_coverage_score"],
            technical_accuracy_score=evaluation["technical_accuracy_score"],
            clarity_score=evaluation["clarity_score"],
            overall_score=evaluation["overall_score"],
            concept_coverage=evaluation["concept_coverage"],
            missing_concepts_json=json.dumps(evaluation["missing_concepts"], ensure_ascii=False),
            technical_accuracy=evaluation["technical_accuracy"],
            clarity=evaluation["clarity"],
            suggestions_json=json.dumps(evaluation["improvement_suggestions"], ensure_ascii=False),
            feedback_text=feedback_text,
        )
        db.session.add(result)

        progress = _get_or_create_progress(topic)
        progress.attempts_count = (progress.attempts_count or 0) + 1
        progress.last_score = evaluation["overall_score"]
        progress.best_score = (
            evaluation["overall_score"]
            if progress.best_score is None
            else max(progress.best_score, evaluation["overall_score"])
        )
        if progress.status != "completed":
            progress.status = "in_progress"
            topic.status = "in_progress"
            progress.completion_percent = max(progress.completion_percent, 65)

        db.session.commit()
        return result
    except Exception:
        db.session.rollback()
        raise


def mark_topic_completed(topic: LearningTopic) -> LearningProgress:
    """Idempotently mark a topic as completed without duplicating progress rows."""
    try:
        progress = _get_or_create_progress(topic)
        progress.status = "completed"
        progress.completion_percent = 100
        if progress.completed_at is None:
            progress.completed_at = _utc_now()
        topic.status = "completed"
        db.session.commit()
        return progress
    except Exception:
        db.session.rollback()
        raise


def compute_user_progress(user_id: int) -> dict[str, Any]:
    """Compute real persisted learning progress metrics strictly for ``user_id``."""
    total_documents = db.session.scalar(
        db.select(func.count(LearningMaterial.id)).where(LearningMaterial.user_id == user_id)
    ) or 0
    processed_documents = db.session.scalar(
        db.select(func.count(LearningMaterial.id)).where(
            LearningMaterial.user_id == user_id,
            LearningMaterial.processing_status == "completed",
        )
    ) or 0
    total_modules = db.session.scalar(
        db.select(func.count(LearningModule.id)).where(LearningModule.user_id == user_id)
    ) or 0
    total_topics = db.session.scalar(
        db.select(func.count(LearningTopic.id)).where(LearningTopic.user_id == user_id)
    ) or 0

    completed_topics = db.session.scalar(
        db.select(func.count(LearningProgress.id)).where(
            LearningProgress.user_id == user_id,
            LearningProgress.status == "completed",
        )
    ) or 0
    in_progress_topics = db.session.scalar(
        db.select(func.count(LearningProgress.id)).where(
            LearningProgress.user_id == user_id,
            LearningProgress.status == "in_progress",
        )
    ) or 0

    assessment_attempts = db.session.scalar(
        db.select(func.count(AssessmentResult.id)).where(AssessmentResult.user_id == user_id)
    ) or 0
    avg_score_raw = db.session.scalar(
        db.select(func.avg(AssessmentResult.overall_score)).where(
            AssessmentResult.user_id == user_id
        )
    )
    average_score = round(float(avg_score_raw), 1) if avg_score_raw is not None else 0.0

    overall_completion_percent = (
        int(round((completed_topics / total_topics) * 100)) if total_topics > 0 else 0
    )

    recent_results = db.session.scalars(
        db.select(AssessmentResult)
        .where(AssessmentResult.user_id == user_id)
        .order_by(AssessmentResult.created_at.desc())
        .limit(8)
    ).all()

    unfinished_topics = db.session.scalars(
        db.select(LearningTopic)
        .where(
            LearningTopic.user_id == user_id,
            LearningTopic.status != "completed",
        )
        .order_by(LearningTopic.updated_at.desc())
        .limit(6)
    ).all()

    roadmaps = db.session.scalars(
        db.select(LearningRoadmap)
        .where(LearningRoadmap.user_id == user_id)
        .order_by(LearningRoadmap.created_at.desc())
        .limit(10)
    ).all()

    roadmap_summaries = []
    for rm in roadmaps:
        rm_topics = [t for m in rm.modules for t in m.topics]
        rm_total = len(rm_topics)
        rm_done = sum(1 for t in rm_topics if t.status == "completed")
        roadmap_summaries.append(
            {
                "id": rm.id,
                "material_id": rm.material_id,
                "subject": rm.material.subject if rm.material else None,
                "title": rm.title,
                "learning_goal": rm.learning_goal,
                "module_count": len(rm.modules),
                "total_topics": rm_total,
                "completed_topics": rm_done,
                "completion_percent": int(round((rm_done / rm_total) * 100)) if rm_total else 0,
            }
        )

    pending_topics = max(0, int(total_topics) - int(completed_topics))

    # Module-wise progress strictly from persisted modules & topics.
    all_modules = db.session.scalars(
        db.select(LearningModule)
        .where(LearningModule.user_id == user_id)
        .order_by(LearningModule.roadmap_id.asc(), LearningModule.order_index.asc())
    ).all()
    module_progress = []
    for mod in all_modules:
        mod_total = len(mod.topics)
        mod_done = sum(1 for t in mod.topics if t.status == "completed")
        mod_in_prog = sum(1 for t in mod.topics if t.status == "in_progress")
        module_progress.append(
            {
                "id": mod.id,
                "roadmap_id": mod.roadmap_id,
                "material_id": mod.material_id,
                "title": mod.title,
                "difficulty": mod.difficulty,
                "estimated_minutes": mod.estimated_minutes,
                "total_topics": mod_total,
                "completed_topics": mod_done,
                "in_progress_topics": mod_in_prog,
                "completion_percent": int(round((mod_done / mod_total) * 100)) if mod_total else 0,
            }
        )

    # Chronological score history (up to 15 most recent attempts, oldest->newest for charts).
    history_rows = list(
        reversed(
            db.session.scalars(
                db.select(AssessmentResult)
                .where(AssessmentResult.user_id == user_id)
                .order_by(AssessmentResult.created_at.desc())
                .limit(15)
            ).all()
        )
    )
    score_history = [
        {
            "id": r.id,
            "topic_id": r.topic_id,
            "question_text": r.question_text[:80],
            "overall_score": r.overall_score,
            "correctness_score": r.correctness_score,
            "concept_coverage_score": r.concept_coverage_score,
            "technical_accuracy_score": r.technical_accuracy_score,
            "clarity_score": r.clarity_score,
            "language": r.language,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in history_rows
    ]

    # Strong vs weak areas aggregated strictly from persisted AssessmentResult rows.
    topic_scores_raw = db.session.execute(
        db.select(
            LearningTopic.id,
            LearningTopic.title,
            func.avg(AssessmentResult.overall_score).label("avg_score"),
            func.count(AssessmentResult.id).label("attempts"),
        )
        .join(AssessmentResult, AssessmentResult.topic_id == LearningTopic.id)
        .where(AssessmentResult.user_id == user_id)
        .group_by(LearningTopic.id, LearningTopic.title)
        .order_by(func.avg(AssessmentResult.overall_score).desc())
    ).all()
    strong_areas = [
        {"topic_id": row.id, "title": row.title, "avg_score": round(float(row.avg_score), 1), "attempts": int(row.attempts)}
        for row in topic_scores_raw
        if float(row.avg_score) >= 75.0
    ][:5]
    weak_areas = [
        {"topic_id": row.id, "title": row.title, "avg_score": round(float(row.avg_score), 1), "attempts": int(row.attempts)}
        for row in reversed(topic_scores_raw)
        if float(row.avg_score) < 75.0
    ][:5]

    # Continue learning topic: prefer most recent in_progress, else first unfinished topic.
    continue_record = db.session.scalar(
        db.select(LearningTopic)
        .where(LearningTopic.user_id == user_id, LearningTopic.status == "in_progress")
        .order_by(LearningTopic.updated_at.desc())
    )
    if continue_record is None and unfinished_topics:
        continue_record = unfinished_topics[0]
    continue_topic = (
        {
            **continue_record.to_dict(),
            "module_title": continue_record.module.title if continue_record.module else None,
        }
        if continue_record is not None
        else None
    )

    # Deterministic recommended next action based on actual persisted state.
    materials_recent = db.session.scalars(
        db.select(LearningMaterial)
        .where(LearningMaterial.user_id == user_id)
        .order_by(LearningMaterial.created_at.desc())
        .limit(5)
    ).all()
    if total_documents == 0:
        recommended_action = {
            "type": "upload",
            "title": "Upload your first study PDF",
            "description": "Add lecture notes, exam guides, or documentation to build a grounded roadmap.",
            "cta": "Go to Library",
            "target_view": "materials",
        }
    elif processed_documents == 0:
        recommended_action = {
            "type": "process",
            "title": "Analyze your uploaded material",
            "description": "Extract real units, chapters, and topics with Sarvam 105B so you can generate a roadmap.",
            "cta": "Open Library",
            "target_view": "materials",
        }
    elif len(roadmaps) == 0:
        recommended_action = {
            "type": "roadmap",
            "title": "Generate your learning roadmap",
            "description": "Turn your analyzed chapters into an ordered study plan matched to your goal.",
            "cta": "Build Roadmap",
            "target_view": "materials",
        }
    elif continue_topic is not None:
        recommended_action = {
            "type": "study",
            "title": f"Continue: {continue_topic['title']}",
            "description": (
                f"Resume in {continue_topic['module_title']}."
                if continue_topic.get("module_title")
                else "Read the grounded explanation and practice an evaluation question."
            ),
            "cta": "Resume Topic",
            "target_view": "study",
            "topic_id": continue_topic["id"],
        }
    else:
        recommended_action = {
            "type": "complete",
            "title": "All roadmap topics completed",
            "description": "Review weak areas in Analytics or upload a new study PDF to keep going.",
            "cta": "View Analytics",
            "target_view": "analytics",
        }

    # Chronological activity feed built purely from real DB records.
    activity_events: list[dict[str, Any]] = []
    for mat in materials_recent:
        activity_events.append(
            {
                "kind": "material",
                "title": f"Uploaded {mat.title}",
                "detail": f"{mat.page_count} pages · {mat.processing_status}",
                "timestamp": mat.created_at.isoformat() if mat.created_at else None,
            }
        )
    for rm in roadmaps[:4]:
        activity_events.append(
            {
                "kind": "roadmap",
                "title": f"Created roadmap: {rm.title}",
                "detail": f"{len(rm.modules)} modules",
                "timestamp": rm.created_at.isoformat() if rm.created_at else None,
            }
        )
    for r in recent_results[:6]:
        activity_events.append(
            {
                "kind": "assessment",
                "title": f"Evaluated answer · {r.overall_score}/100",
                "detail": r.question_text[:80],
                "timestamp": r.created_at.isoformat() if r.created_at else None,
            }
        )
    done_progress = db.session.scalars(
        db.select(LearningProgress)
        .where(
            LearningProgress.user_id == user_id,
            LearningProgress.status == "completed",
            LearningProgress.completed_at.is_not(None),
        )
        .order_by(LearningProgress.completed_at.desc())
        .limit(5)
    ).all()
    for pr in done_progress:
        activity_events.append(
            {
                "kind": "completed",
                "title": f"Completed {pr.topic.title if pr.topic else 'topic'}",
                "detail": "Marked complete",
                "timestamp": pr.completed_at.isoformat() if pr.completed_at else None,
            }
        )
    activity_events.sort(key=lambda e: e["timestamp"] or "", reverse=True)

    return {
        "total_documents": int(total_documents),
        "processed_documents": int(processed_documents),
        "total_modules": int(total_modules),
        "total_topics": int(total_topics),
        "completed_topics": int(completed_topics),
        "pending_topics": pending_topics,
        "in_progress_topics": int(in_progress_topics),
        "assessment_attempts": int(assessment_attempts),
        "average_score": average_score,
        "overall_completion_percent": overall_completion_percent,
        "recent_results": [r.to_dict() for r in recent_results],
        "unfinished_topics": [t.to_dict() for t in unfinished_topics],
        "roadmaps": roadmap_summaries,
        "module_progress": module_progress,
        "score_history": score_history,
        "strong_areas": strong_areas,
        "weak_areas": weak_areas,
        "continue_topic": continue_topic,
        "recommended_next_action": recommended_action,
        "activity_history": activity_events[:10],
    }
