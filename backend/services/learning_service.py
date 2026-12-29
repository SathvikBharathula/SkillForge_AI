"""Learning Engine service: roadmaps, grounded explanations, assessments, and progress."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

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
    _call_chat_completions_v2,
    _parse_json_object,
    evaluate_answer,
    generate_explanation,
    generate_feedback,
    generate_questions,
)
from backend.services.sarvam_client import (
    SarvamInvalidResponseError,
    SarvamValidationError,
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


def _validate_roadmap_payload(raw: dict[str, Any], fallback_title: str) -> dict[str, Any]:
    title = str(raw.get("title") or f"{fallback_title} Roadmap").strip()[:200]
    summary = str(raw.get("summary") or "").strip()[:800]
    raw_modules = raw.get("modules")
    if not isinstance(raw_modules, list) or not raw_modules:
        raise SarvamInvalidResponseError(
            "Roadmap generation returned no learning modules."
        )

    modules: list[dict[str, Any]] = []
    for m_idx, mod in enumerate(raw_modules, start=1):
        if not isinstance(mod, dict):
            continue
        mod_title = str(mod.get("title") or "").strip()[:200]
        if not mod_title:
            continue
        diff = str(mod.get("difficulty") or "medium").strip().lower()
        if diff not in ALLOWED_DIFFICULTIES:
            diff = "medium"

        topics: list[dict[str, Any]] = []
        raw_topics = mod.get("topics")
        if isinstance(raw_topics, list):
            for t_idx, topic in enumerate(raw_topics, start=1):
                if isinstance(topic, str):
                    t_title = topic.strip()[:200]
                    if not t_title:
                        continue
                    topics.append(
                        {
                            "order_index": t_idx,
                            "title": t_title,
                            "description": "",
                            "key_concepts": [],
                            "difficulty": diff,
                            "estimated_minutes": 15,
                        }
                    )
                elif isinstance(topic, dict):
                    t_title = str(topic.get("title") or "").strip()[:200]
                    if not t_title:
                        continue
                    t_diff = str(topic.get("difficulty") or diff).strip().lower()
                    if t_diff not in ALLOWED_DIFFICULTIES:
                        t_diff = diff
                    topics.append(
                        {
                            "order_index": t_idx,
                            "title": t_title,
                            "description": str(topic.get("description") or "").strip()[:600],
                            "key_concepts": _clean_str_list(topic.get("key_concepts"), limit=10),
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
                "order_index": m_idx,
                "title": mod_title,
                "description": str(mod.get("description") or "").strip()[:800],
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
        raise SarvamInvalidResponseError("Roadmap generation produced no valid modules.")

    return {
        "title": title,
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

    system_prompt = (
        "You are SkillForge AI, a senior curriculum designer. "
        "Build an ordered, personalized learning roadmap strictly grounded in the provided "
        "document_structure. Do NOT invent unrelated chapters or topics.\n"
        "Respond with a single valid JSON object (no markdown fences) with this exact shape:\n"
        "{\n"
        '  "title": "string",\n'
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
            "document_structure": document_structure,
        },
        ensure_ascii=False,
    )

    raw = _call_chat_completions_v2(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.3,
        max_tokens=2600,
        expect_json=True,
    )
    fallback_title = str(document_structure.get("title") or "Study Material")
    return _validate_roadmap_payload(_parse_json_object(raw), fallback_title)


def create_and_save_roadmap(
    *,
    user_id: int,
    material: LearningMaterial,
    learning_goal: str,
    available_time: str,
    current_knowledge: str,
) -> LearningRoadmap:
    """Generate a personalized roadmap via Sarvam 105B and persist modules/topics."""
    structure = material.get_structure()
    if not structure:
        raise SarvamValidationError(
            "This document has not been analyzed yet. Process the PDF first."
        )

    plan = generate_learning_roadmap(
        document_structure=structure,
        learning_goal=learning_goal,
        available_time=available_time,
        current_knowledge=current_knowledge,
    )

    roadmap = LearningRoadmap(
        user_id=user_id,
        material_id=material.id,
        title=plan["title"],
        learning_goal=learning_goal.strip(),
        available_time=available_time.strip(),
        current_knowledge=current_knowledge.strip(),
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
        progress = _get_or_create_progress(topic_record)
        if progress.status != "completed":
            progress.status = "in_progress"
            topic_record.status = "in_progress"
            progress.completion_percent = max(progress.completion_percent, 25)
        db.session.commit()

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

    evaluation = evaluate_answer(
        question=resolved_question,
        expected_concepts=resolved_concepts,
        student_answer=clean_answer,
        language=language,
    )
    feedback_text = (
        generate_feedback(evaluation, language=language) if include_feedback else None
    )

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


def mark_topic_completed(topic: LearningTopic) -> LearningProgress:
    """Idempotently mark a topic as completed without duplicating progress rows."""
    progress = _get_or_create_progress(topic)
    progress.status = "completed"
    progress.completion_percent = 100
    if progress.completed_at is None:
        progress.completed_at = _utc_now()
    topic.status = "completed"
    db.session.commit()
    return progress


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
                "title": rm.title,
                "learning_goal": rm.learning_goal,
                "module_count": len(rm.modules),
                "total_topics": rm_total,
                "completed_topics": rm_done,
                "completion_percent": int(round((rm_done / rm_total) * 100)) if rm_total else 0,
            }
        )

    return {
        "total_documents": int(total_documents),
        "processed_documents": int(processed_documents),
        "total_modules": int(total_modules),
        "total_topics": int(total_topics),
        "completed_topics": int(completed_topics),
        "in_progress_topics": int(in_progress_topics),
        "assessment_attempts": int(assessment_attempts),
        "average_score": average_score,
        "overall_completion_percent": overall_completion_percent,
        "recent_results": [r.to_dict() for r in recent_results],
        "unfinished_topics": [t.to_dict() for t in unfinished_topics],
        "roadmaps": roadmap_summaries,
    }
