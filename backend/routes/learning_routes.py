"""Authenticated API routes for Phase 3: Materials, Roadmaps, Learning, Assessments & Progress."""

from __future__ import annotations

from typing import Any

from flask import Blueprint, jsonify, request
from flask.typing import ResponseReturnValue

from backend.extensions import db
from backend.models.learning import (
    Assessment,
    LearningMaterial,
    LearningModule,
    LearningRoadmap,
    LearningTopic,
)
from backend.routes.auth_routes import get_authenticated_user, login_required_api
from backend.services.document_service import (
    delete_material_record,
    save_uploaded_material,
)
from backend.services.document_understanding_service import analyze_material
from backend.services.learning_service import (
    compute_user_progress,
    create_and_save_roadmap,
    evaluate_topic_answer,
    explain_topic_with_material,
    generate_topic_questions,
    mark_topic_completed,
)
from backend.services.sarvam_client import SarvamServiceError, SarvamValidationError

learning_bp = Blueprint("learning", __name__, url_prefix="/api")


def _json_error(error: SarvamServiceError) -> ResponseReturnValue:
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


def _not_found(label: str) -> ResponseReturnValue:
    return (
        jsonify(
            {
                "status": "error",
                "code": "not_found",
                "message": f"{label} not found.",
            }
        ),
        404,
    )


def _extract_json_object() -> dict[str, Any]:
    if not request.is_json:
        raise SarvamValidationError("Request body must be valid JSON.")
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise SarvamValidationError("Invalid JSON payload.")
    return payload


def _get_owned_material(material_id: int, user_id: int) -> LearningMaterial | None:
    return db.session.scalar(
        db.select(LearningMaterial).where(
            LearningMaterial.id == material_id,
            LearningMaterial.user_id == user_id,
        )
    )


def _get_owned_roadmap(roadmap_id: int, user_id: int) -> LearningRoadmap | None:
    return db.session.scalar(
        db.select(LearningRoadmap).where(
            LearningRoadmap.id == roadmap_id,
            LearningRoadmap.user_id == user_id,
        )
    )


def _get_owned_module(module_id: int, user_id: int) -> LearningModule | None:
    return db.session.scalar(
        db.select(LearningModule).where(
            LearningModule.id == module_id,
            LearningModule.user_id == user_id,
        )
    )


def _get_owned_topic(topic_id: int, user_id: int) -> LearningTopic | None:
    return db.session.scalar(
        db.select(LearningTopic).where(
            LearningTopic.id == topic_id,
            LearningTopic.user_id == user_id,
        )
    )


def _get_owned_assessment(assessment_id: int, user_id: int) -> Assessment | None:
    return db.session.scalar(
        db.select(Assessment).where(
            Assessment.id == assessment_id,
            Assessment.user_id == user_id,
        )
    )


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------

@learning_bp.post("/materials/upload")
@login_required_api
def upload_material() -> ResponseReturnValue:
    user = get_authenticated_user()
    assert user is not None

    uploaded_file = request.files.get("file") or request.files.get("pdf")
    title = request.form.get("title")
    language = request.form.get("language", "en-IN")

    try:
        material = save_uploaded_material(
            user_id=user.id,
            file_storage=uploaded_file,
            title=title,
            language=language,
        )
    except SarvamServiceError as exc:
        return _json_error(exc)

    return (
        jsonify(
            {
                "status": "success",
                "message": (
                    "PDF uploaded, but OCR is required because no extractable text was found."
                    if material.ocr_required
                    else "Study material uploaded and text extracted successfully."
                ),
                "material": material.to_dict(include_structure=False),
            }
        ),
        201,
    )


@learning_bp.get("/materials")
@login_required_api
def list_materials() -> ResponseReturnValue:
    user = get_authenticated_user()
    assert user is not None

    materials = db.session.scalars(
        db.select(LearningMaterial)
        .where(LearningMaterial.user_id == user.id)
        .order_by(LearningMaterial.created_at.desc())
    ).all()

    return (
        jsonify(
            {
                "status": "success",
                "materials": [m.to_dict(include_structure=False) for m in materials],
            }
        ),
        200,
    )


@learning_bp.get("/materials/<int:material_id>")
@login_required_api
def get_material(material_id: int) -> ResponseReturnValue:
    user = get_authenticated_user()
    assert user is not None

    material = _get_owned_material(material_id, user.id)
    if material is None:
        return _not_found("Study material")

    return (
        jsonify(
            {
                "status": "success",
                "material": material.to_dict(include_structure=True),
            }
        ),
        200,
    )


@learning_bp.delete("/materials/<int:material_id>")
@login_required_api
def delete_material(material_id: int) -> ResponseReturnValue:
    user = get_authenticated_user()
    assert user is not None

    material = _get_owned_material(material_id, user.id)
    if material is None:
        return _not_found("Study material")

    delete_material_record(material)
    return (
        jsonify(
            {
                "status": "success",
                "message": "Study material deleted successfully.",
            }
        ),
        200,
    )


@learning_bp.post("/materials/<int:material_id>/process")
@login_required_api
def process_material(material_id: int) -> ResponseReturnValue:
    user = get_authenticated_user()
    assert user is not None

    material = _get_owned_material(material_id, user.id)
    if material is None:
        return _not_found("Study material")

    try:
        outline = analyze_material(material)
    except SarvamServiceError as exc:
        return _json_error(exc)

    return (
        jsonify(
            {
                "status": "success",
                "message": "Document analyzed successfully.",
                "material": material.to_dict(include_structure=True),
                "structure": outline,
            }
        ),
        200,
    )


# ---------------------------------------------------------------------------
# Roadmaps
# ---------------------------------------------------------------------------

@learning_bp.post("/materials/<int:material_id>/roadmap")
@login_required_api
def create_material_roadmap(material_id: int) -> ResponseReturnValue:
    user = get_authenticated_user()
    assert user is not None

    material = _get_owned_material(material_id, user.id)
    if material is None:
        return _not_found("Study material")

    try:
        payload = _extract_json_object()
        roadmap = create_and_save_roadmap(
            user_id=user.id,
            material=material,
            learning_goal=payload.get("learning_goal", ""),
            available_time=payload.get("available_time", ""),
            current_knowledge=payload.get("current_knowledge", ""),
        )
    except SarvamServiceError as exc:
        return _json_error(exc)

    return (
        jsonify(
            {
                "status": "success",
                "message": "Personalized learning roadmap generated and saved.",
                "roadmap": roadmap.to_dict(include_modules=True),
            }
        ),
        201,
    )


@learning_bp.get("/materials/<int:material_id>/roadmap")
@login_required_api
def get_material_roadmaps(material_id: int) -> ResponseReturnValue:
    user = get_authenticated_user()
    assert user is not None

    material = _get_owned_material(material_id, user.id)
    if material is None:
        return _not_found("Study material")

    roadmaps = [rm.to_dict(include_modules=True) for rm in material.roadmaps]
    return (
        jsonify(
            {
                "status": "success",
                "roadmap": roadmaps[0] if roadmaps else None,
                "roadmaps": roadmaps,
            }
        ),
        200,
    )


@learning_bp.get("/roadmaps/<int:roadmap_id>")
@login_required_api
def get_roadmap(roadmap_id: int) -> ResponseReturnValue:
    user = get_authenticated_user()
    assert user is not None

    roadmap = _get_owned_roadmap(roadmap_id, user.id)
    if roadmap is None:
        return _not_found("Learning roadmap")

    return (
        jsonify(
            {
                "status": "success",
                "roadmap": roadmap.to_dict(include_modules=True),
            }
        ),
        200,
    )


# ---------------------------------------------------------------------------
# Learning & Explanations
# ---------------------------------------------------------------------------

@learning_bp.post("/learning/explain")
@login_required_api
def explain_learning_topic() -> ResponseReturnValue:
    user = get_authenticated_user()
    assert user is not None

    try:
        payload = _extract_json_object()
        topic_id = payload.get("topic_id")
        material_id = payload.get("material_id")
        language = payload.get("language", "en-IN")

        topic_record: LearningTopic | None = None
        if topic_id is not None:
            if isinstance(topic_id, bool) or not isinstance(topic_id, int):
                raise SarvamValidationError("topic_id must be an integer.")
            topic_record = _get_owned_topic(topic_id, user.id)
            if topic_record is None:
                return _not_found("Learning topic")
            material = _get_owned_material(topic_record.material_id, user.id)
            if material is None:
                return _not_found("Study material")
            topic_title = topic_record.title
            topic_description = topic_record.description or ""
        else:
            if isinstance(material_id, bool) or not isinstance(material_id, int):
                raise SarvamValidationError("Either topic_id or integer material_id is required.")
            material = _get_owned_material(material_id, user.id)
            if material is None:
                return _not_found("Study material")
            topic_title = payload.get("topic", "")
            topic_description = payload.get("description", "")

        explanation = explain_topic_with_material(
            material=material,
            topic_title=topic_title,
            topic_description=topic_description,
            language=language,
            topic_record=topic_record,
        )
    except SarvamServiceError as exc:
        return _json_error(exc)

    return (
        jsonify(
            {
                "status": "success",
                "explanation": explanation,
            }
        ),
        200,
    )


@learning_bp.get("/learning/modules/<int:module_id>")
@login_required_api
def get_module(module_id: int) -> ResponseReturnValue:
    user = get_authenticated_user()
    assert user is not None

    module = _get_owned_module(module_id, user.id)
    if module is None:
        return _not_found("Learning module")

    return (
        jsonify(
            {
                "status": "success",
                "module": module.to_dict(include_topics=True),
            }
        ),
        200,
    )


@learning_bp.get("/learning/topics/<int:topic_id>")
@login_required_api
def get_topic(topic_id: int) -> ResponseReturnValue:
    user = get_authenticated_user()
    assert user is not None

    topic = _get_owned_topic(topic_id, user.id)
    if topic is None:
        return _not_found("Learning topic")

    return (
        jsonify(
            {
                "status": "success",
                "topic": topic.to_dict(include_details=True),
            }
        ),
        200,
    )


# ---------------------------------------------------------------------------
# Adaptive Assessments
# ---------------------------------------------------------------------------

@learning_bp.post("/learning/topics/<int:topic_id>/questions")
@login_required_api
def create_topic_questions(topic_id: int) -> ResponseReturnValue:
    user = get_authenticated_user()
    assert user is not None

    topic = _get_owned_topic(topic_id, user.id)
    if topic is None:
        return _not_found("Learning topic")

    material = _get_owned_material(topic.material_id, user.id)
    if material is None:
        return _not_found("Study material")

    try:
        payload = _extract_json_object()
        assessment = generate_topic_questions(
            topic=topic,
            material=material,
            difficulty=payload.get("difficulty", topic.difficulty or "medium"),
            count=payload.get("count", 3),
        )
    except SarvamServiceError as exc:
        return _json_error(exc)

    return (
        jsonify(
            {
                "status": "success",
                "assessment": assessment.to_dict(include_results=True),
            }
        ),
        201,
    )


@learning_bp.post("/learning/topics/<int:topic_id>/evaluate")
@login_required_api
def submit_topic_answer(topic_id: int) -> ResponseReturnValue:
    user = get_authenticated_user()
    assert user is not None

    topic = _get_owned_topic(topic_id, user.id)
    if topic is None:
        return _not_found("Learning topic")

    try:
        payload = _extract_json_object()
        assessment_id = payload.get("assessment_id")
        assessment: Assessment | None = None
        if assessment_id is not None:
            if isinstance(assessment_id, bool) or not isinstance(assessment_id, int):
                raise SarvamValidationError("assessment_id must be an integer.")
            assessment = _get_owned_assessment(assessment_id, user.id)
            if assessment is None or assessment.topic_id != topic.id:
                return _not_found("Assessment")

        raw_index = payload.get("question_index", 0)
        if isinstance(raw_index, bool) or not isinstance(raw_index, int):
            raise SarvamValidationError("question_index must be an integer.")

        result = evaluate_topic_answer(
            topic=topic,
            assessment=assessment,
            question_index=raw_index,
            question_text=payload.get("question"),
            expected_concepts=payload.get("expected_concepts"),
            student_answer=payload.get("student_answer", ""),
            language=payload.get("language", "en-IN"),
            include_feedback=bool(payload.get("include_feedback", True)),
        )
    except SarvamServiceError as exc:
        return _json_error(exc)

    return (
        jsonify(
            {
                "status": "success",
                "result": result.to_dict(),
            }
        ),
        201,
    )


@learning_bp.get("/assessments/<int:assessment_id>/results")
@login_required_api
def get_assessment_results(assessment_id: int) -> ResponseReturnValue:
    user = get_authenticated_user()
    assert user is not None

    assessment = _get_owned_assessment(assessment_id, user.id)
    if assessment is None:
        return _not_found("Assessment")

    return (
        jsonify(
            {
                "status": "success",
                "assessment": assessment.to_dict(include_results=True),
                "results": [r.to_dict() for r in assessment.results],
            }
        ),
        200,
    )


# ---------------------------------------------------------------------------
# Progress Tracking
# ---------------------------------------------------------------------------

@learning_bp.post("/learning/topics/<int:topic_id>/complete")
@login_required_api
def complete_topic(topic_id: int) -> ResponseReturnValue:
    user = get_authenticated_user()
    assert user is not None

    topic = _get_owned_topic(topic_id, user.id)
    if topic is None:
        return _not_found("Learning topic")

    progress = mark_topic_completed(topic)
    return (
        jsonify(
            {
                "status": "success",
                "message": "Topic marked as completed.",
                "progress": progress.to_dict(),
            }
        ),
        200,
    )


@learning_bp.get("/progress")
@login_required_api
def get_progress() -> ResponseReturnValue:
    user = get_authenticated_user()
    assert user is not None

    progress = compute_user_progress(user.id)
    return (
        jsonify(
            {
                "status": "success",
                "progress": progress,
            }
        ),
        200,
    )
