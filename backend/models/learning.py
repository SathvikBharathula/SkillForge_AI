"""SQLAlchemy learning domain models for SkillForge AI Phase 3.

All learner records are strictly scoped by ``user_id`` with safe cascading
deletion and timestamps. Existing ``users`` data is preserved cleanly.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from backend.extensions import db

PLANNED_LEARNING_MODELS: tuple[str, ...] = (
    "LearningMaterial",
    "LearningModule",
    "Assessment",
    "AssessmentResult",
    "LearningProgress",
)


def _utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def _load_json(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return default


def _dump_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


class LearningMaterial(db.Model):
    """Uploaded study document owned by a single authenticated learner."""

    __tablename__ = "learning_materials"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title = db.Column(db.String(200), nullable=False)
    original_filename = db.Column(db.String(255), nullable=False)
    internal_filename = db.Column(db.String(255), unique=True, nullable=False)
    mime_type = db.Column(db.String(100), nullable=False, default="application/pdf")
    file_size = db.Column(db.Integer, nullable=False)
    page_count = db.Column(db.Integer, nullable=False, default=0)
    char_count = db.Column(db.Integer, nullable=False, default=0)
    language = db.Column(db.String(32), nullable=False, default="en-IN")
    processing_status = db.Column(
        db.String(30), nullable=False, default="uploaded", index=True
    )
    processing_error = db.Column(db.Text, nullable=True)
    ocr_required = db.Column(db.Boolean, nullable=False, default=False)
    extracted_text_json = db.Column(db.Text, nullable=True)
    subject = db.Column(db.String(120), nullable=True)
    structure_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now,
    )

    roadmaps = db.relationship(
        "LearningRoadmap",
        back_populates="material",
        cascade="all, delete-orphan",
        order_by="LearningRoadmap.created_at.desc()",
    )
    modules = db.relationship(
        "LearningModule",
        back_populates="material",
        cascade="all, delete-orphan",
    )
    assessments = db.relationship(
        "Assessment",
        back_populates="material",
        cascade="all, delete-orphan",
    )
    progress_records = db.relationship(
        "LearningProgress",
        back_populates="material",
        cascade="all, delete-orphan",
    )

    def get_pages(self) -> list[dict[str, Any]]:
        """Return extracted page objects ``[{'page': int, 'text': str}, ...]``."""
        pages = _load_json(self.extracted_text_json, [])
        return pages if isinstance(pages, list) else []

    def get_structure(self) -> dict[str, Any] | None:
        """Return the validated AI-extracted document outline if analyzed."""
        parsed = _load_json(self.structure_json, None)
        return parsed if isinstance(parsed, dict) else None

    def to_dict(self, *, include_structure: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "user_id": self.user_id,
            "title": self.title,
            "original_filename": self.original_filename,
            "mime_type": self.mime_type,
            "file_size": self.file_size,
            "page_count": self.page_count,
            "char_count": self.char_count,
            "language": self.language,
            "subject": self.subject,
            "processing_status": self.processing_status,
            "processing_error": self.processing_error,
            "ocr_required": self.ocr_required,
            "has_structure": bool(self.structure_json),
            "roadmap_count": len(self.roadmaps),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_structure:
            payload["structure"] = self.get_structure()
            payload["roadmaps"] = [rm.to_dict(include_modules=False) for rm in self.roadmaps]
        return payload


class LearningRoadmap(db.Model):
    """Personalized ordered learning roadmap generated from a LearningMaterial."""

    __tablename__ = "learning_roadmaps"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    material_id = db.Column(
        db.Integer,
        db.ForeignKey("learning_materials.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title = db.Column(db.String(200), nullable=False)
    learning_goal = db.Column(db.Text, nullable=False)
    available_time = db.Column(db.String(120), nullable=False)
    current_knowledge = db.Column(db.String(80), nullable=False)
    summary = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now,
    )

    material = db.relationship("LearningMaterial", back_populates="roadmaps")
    modules = db.relationship(
        "LearningModule",
        back_populates="roadmap",
        cascade="all, delete-orphan",
        order_by="LearningModule.order_index.asc()",
    )

    def to_dict(self, *, include_modules: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "user_id": self.user_id,
            "material_id": self.material_id,
            "subject": self.material.subject if self.material else None,
            "title": self.title,
            "learning_goal": self.learning_goal,
            "available_time": self.available_time,
            "current_knowledge": self.current_knowledge,
            "summary": self.summary,
            "module_count": len(self.modules),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_modules:
            payload["modules"] = [m.to_dict(include_topics=True) for m in self.modules]
        return payload


class LearningModule(db.Model):
    """Structured learning module belonging to a saved roadmap."""

    __tablename__ = "learning_modules"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    material_id = db.Column(
        db.Integer,
        db.ForeignKey("learning_materials.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    roadmap_id = db.Column(
        db.Integer,
        db.ForeignKey("learning_roadmaps.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    prerequisites_json = db.Column(db.Text, nullable=True)
    objectives_json = db.Column(db.Text, nullable=True)
    estimated_minutes = db.Column(db.Integer, nullable=False, default=30)
    difficulty = db.Column(db.String(30), nullable=False, default="medium")
    order_index = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now,
    )

    material = db.relationship("LearningMaterial", back_populates="modules")
    roadmap = db.relationship("LearningRoadmap", back_populates="modules")
    topics = db.relationship(
        "LearningTopic",
        back_populates="module",
        cascade="all, delete-orphan",
        order_by="LearningTopic.order_index.asc()",
    )

    def to_dict(self, *, include_topics: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "user_id": self.user_id,
            "material_id": self.material_id,
            "roadmap_id": self.roadmap_id,
            "title": self.title,
            "description": self.description or "",
            "prerequisites": _load_json(self.prerequisites_json, []),
            "objectives": _load_json(self.objectives_json, []),
            "estimated_minutes": self.estimated_minutes,
            "difficulty": self.difficulty,
            "order_index": self.order_index,
            "topic_count": len(self.topics),
            "completed_topics": sum(1 for t in self.topics if t.status == "completed"),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_topics:
            payload["topics"] = [t.to_dict() for t in self.topics]
        return payload


class LearningTopic(db.Model):
    """Individual ordered topic inside a LearningModule."""

    __tablename__ = "learning_topics"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    material_id = db.Column(
        db.Integer,
        db.ForeignKey("learning_materials.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    module_id = db.Column(
        db.Integer,
        db.ForeignKey("learning_modules.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    key_concepts_json = db.Column(db.Text, nullable=True)
    difficulty = db.Column(db.String(30), nullable=False, default="medium")
    estimated_minutes = db.Column(db.Integer, nullable=False, default=15)
    order_index = db.Column(db.Integer, nullable=False, default=0)
    status = db.Column(db.String(30), nullable=False, default="not_started")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now,
    )

    module = db.relationship("LearningModule", back_populates="topics")
    assessments = db.relationship(
        "Assessment",
        back_populates="topic",
        cascade="all, delete-orphan",
        order_by="Assessment.created_at.desc()",
    )
    progress = db.relationship(
        "LearningProgress",
        back_populates="topic",
        uselist=False,
        cascade="all, delete-orphan",
    )

    def to_dict(self, *, include_details: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "user_id": self.user_id,
            "material_id": self.material_id,
            "module_id": self.module_id,
            "title": self.title,
            "description": self.description or "",
            "key_concepts": _load_json(self.key_concepts_json, []),
            "difficulty": self.difficulty,
            "estimated_minutes": self.estimated_minutes,
            "order_index": self.order_index,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_details:
            payload["module_title"] = self.module.title if self.module else None
            payload["progress"] = self.progress.to_dict() if self.progress else None
            payload["assessments"] = [a.to_dict(include_results=True) for a in self.assessments]
        return payload


class Assessment(db.Model):
    """Generated practice assessment linked to a learner's topic."""

    __tablename__ = "assessments"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    material_id = db.Column(
        db.Integer,
        db.ForeignKey("learning_materials.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    module_id = db.Column(
        db.Integer,
        db.ForeignKey("learning_modules.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    topic_id = db.Column(
        db.Integer,
        db.ForeignKey("learning_topics.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    difficulty = db.Column(db.String(30), nullable=False, default="medium")
    mode = db.Column(db.String(20), nullable=False, default="text")
    questions_json = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now,
    )

    material = db.relationship("LearningMaterial", back_populates="assessments")
    topic = db.relationship("LearningTopic", back_populates="assessments")
    results = db.relationship(
        "AssessmentResult",
        back_populates="assessment",
        cascade="all, delete-orphan",
        order_by="AssessmentResult.created_at.desc()",
    )

    def get_questions(self) -> list[dict[str, Any]]:
        parsed = _load_json(self.questions_json, [])
        return parsed if isinstance(parsed, list) else []

    def to_dict(self, *, include_results: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "user_id": self.user_id,
            "material_id": self.material_id,
            "module_id": self.module_id,
            "topic_id": self.topic_id,
            "difficulty": self.difficulty,
            "mode": self.mode,
            "questions": self.get_questions(),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_results:
            payload["results"] = [r.to_dict() for r in self.results]
        return payload


class AssessmentResult(db.Model):
    """Persisted rubric evaluation for a single student answer attempt."""

    __tablename__ = "assessment_results"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    assessment_id = db.Column(
        db.Integer,
        db.ForeignKey("assessments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    material_id = db.Column(
        db.Integer,
        db.ForeignKey("learning_materials.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    module_id = db.Column(
        db.Integer,
        db.ForeignKey("learning_modules.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    topic_id = db.Column(
        db.Integer,
        db.ForeignKey("learning_topics.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    question_index = db.Column(db.Integer, nullable=False, default=0)
    question_text = db.Column(db.Text, nullable=False)
    expected_concepts_json = db.Column(db.Text, nullable=False)
    student_answer = db.Column(db.Text, nullable=False)
    language = db.Column(db.String(32), nullable=False, default="en-IN")
    correctness_score = db.Column(db.Integer, nullable=False)
    concept_coverage_score = db.Column(db.Integer, nullable=False)
    technical_accuracy_score = db.Column(db.Integer, nullable=False)
    clarity_score = db.Column(db.Integer, nullable=False)
    overall_score = db.Column(db.Integer, nullable=False)
    concept_coverage = db.Column(db.Text, nullable=True)
    missing_concepts_json = db.Column(db.Text, nullable=True)
    technical_accuracy = db.Column(db.Text, nullable=True)
    clarity = db.Column(db.Text, nullable=True)
    suggestions_json = db.Column(db.Text, nullable=True)
    feedback_text = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utc_now)

    assessment = db.relationship("Assessment", back_populates="results")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "assessment_id": self.assessment_id,
            "material_id": self.material_id,
            "module_id": self.module_id,
            "topic_id": self.topic_id,
            "question_index": self.question_index,
            "question_text": self.question_text,
            "expected_concepts": _load_json(self.expected_concepts_json, []),
            "student_answer": self.student_answer,
            "language": self.language,
            "correctness_score": self.correctness_score,
            "concept_coverage_score": self.concept_coverage_score,
            "technical_accuracy_score": self.technical_accuracy_score,
            "clarity_score": self.clarity_score,
            "overall_score": self.overall_score,
            "concept_coverage": self.concept_coverage or "",
            "missing_concepts": _load_json(self.missing_concepts_json, []),
            "technical_accuracy": self.technical_accuracy or "",
            "clarity": self.clarity or "",
            "improvement_suggestions": _load_json(self.suggestions_json, []),
            "feedback_text": self.feedback_text,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class LearningProgress(db.Model):
    """Per-user progress record unique per ``(user_id, topic_id)``."""

    __tablename__ = "learning_progress"
    __table_args__ = (
        db.UniqueConstraint("user_id", "topic_id", name="uq_learning_progress_user_topic"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    material_id = db.Column(
        db.Integer,
        db.ForeignKey("learning_materials.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    module_id = db.Column(
        db.Integer,
        db.ForeignKey("learning_modules.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    topic_id = db.Column(
        db.Integer,
        db.ForeignKey("learning_topics.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status = db.Column(db.String(30), nullable=False, default="in_progress")
    completion_percent = db.Column(db.Integer, nullable=False, default=0)
    last_score = db.Column(db.Integer, nullable=True)
    best_score = db.Column(db.Integer, nullable=True)
    attempts_count = db.Column(db.Integer, nullable=False, default=0)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now,
    )

    material = db.relationship("LearningMaterial", back_populates="progress_records")
    topic = db.relationship("LearningTopic", back_populates="progress")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "material_id": self.material_id,
            "module_id": self.module_id,
            "topic_id": self.topic_id,
            "status": self.status,
            "completion_percent": self.completion_percent,
            "last_score": self.last_score,
            "best_score": self.best_score,
            "attempts_count": self.attempts_count,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
