"""Architectural blueprint for future SkillForge AI learning domain models.

Phase 1 intentionally registers only the ``users`` table in SQLite. The domain
entities listed below are documented here to keep future phases consistent:

- LearningMaterial:
    Uploaded study resources (PDF, Markdown, text, DOCX) owned by a User.
    Planned fields: id, user_id (FK -> users.id), title, file_name, storage_path,
    mime_type, language, uploaded_at.

- LearningModule:
    Structured roadmap modules generated from a LearningMaterial.
    Planned fields: id, material_id (FK -> learning_materials.id), title,
    summary, difficulty, order_index, estimated_minutes.

- Assessment:
    Adaptive technical or interview practice sessions linked to a module.
    Planned fields: id, user_id (FK -> users.id), module_id (FK -> learning_modules.id),
    mode (text/voice), difficulty, language, created_at.

- AssessmentResult:
    Evaluation outcomes and personalized feedback for a completed Assessment.
    Planned fields: id, assessment_id (FK -> assessments.id), score,
    strengths_json, gaps_json, feedback_text, evaluated_at.

- LearningProgress:
    Per-user mastery and completion tracking across modules.
    Planned fields: id, user_id (FK -> users.id), module_id (FK -> learning_modules.id),
    status, completion_percent, mastery_score, last_activity_at.
"""

from __future__ import annotations

PLANNED_LEARNING_MODELS: tuple[str, ...] = (
    "LearningMaterial",
    "LearningModule",
    "Assessment",
    "AssessmentResult",
    "LearningProgress",
)
