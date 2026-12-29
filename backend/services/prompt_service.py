"""Structured prompt templates for SkillForge AI learning & evaluation tasks."""

from __future__ import annotations

from typing import Any

LANGUAGE_LABELS: dict[str, str] = {
    "en-IN": "Indian English",
    "te-IN": "Telugu (with clear technical English terms where natural)",
    "te-en": "Natural Telugu-English code-mixed language (Tenglish)",
    "hi-IN": "Hindi (with clear technical English terms where natural)",
    "hi-en": "Natural Hindi-English code-mixed language (Hinglish)",
    "ta-IN": "Tamil (with clear technical English terms where natural)",
    "kn-IN": "Kannada (with clear technical English terms where natural)",
    "ml-IN": "Malayalam (with clear technical English terms where natural)",
    "bn-IN": "Bengali (with clear technical English terms where natural)",
    "mr-IN": "Marathi (with clear technical English terms where natural)",
    "gu-IN": "Gujarati (with clear technical English terms where natural)",
    "pa-IN": "Punjabi (with clear technical English terms where natural)",
    "od-IN": "Odia (with clear technical English terms where natural)",
}


def describe_language(language: str) -> str:
    """Return a clear instruction label for the requested language."""
    normalized = (language or "en-IN").strip()
    return LANGUAGE_LABELS.get(normalized, normalized)


def build_explanation_messages(
    topic: str,
    context: str = "",
    language: str = "en-IN",
) -> list[dict[str, str]]:
    """Build chat messages for structured concept explanations."""
    lang_desc = describe_language(language)
    system_prompt = (
        "You are SkillForge AI, an expert technical mentor who teaches concepts clearly and accurately. "
        "Always respond with a single valid JSON object (no markdown fences, no prose outside JSON) "
        "containing exactly these keys:\n"
        "- \"simple_explanation\": string (intuitive beginner-friendly explanation)\n"
        "- \"technical_explanation\": string (accurate engineering explanation)\n"
        "- \"practical_example\": string (concise real-world or code example)\n"
        "- \"important_concepts\": array of 3 to 6 short strings\n"
        "- \"short_recap\": string (1 to 2 sentence takeaway)"
    )

    user_parts = [
        f"Explain the topic: {topic}",
        f"Target language: {lang_desc}",
    ]
    if context:
        user_parts.append(f"Additional learning context:\n{context}")

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]


def build_questions_messages(
    topic: str,
    difficulty: str,
    count: int,
    context: str = "",
) -> list[dict[str, str]]:
    """Build chat messages for adaptive technical interview question generation."""
    system_prompt = (
        "You are SkillForge AI, a senior technical interviewer designing fair, practical questions. "
        "Always respond with a single valid JSON object (no markdown fences, no prose outside JSON) "
        "with this exact shape:\n"
        "{\n"
        '  "questions": [\n'
        "    {\n"
        '      "question": "string",\n'
        '      "expected_concepts": ["short concept 1", "short concept 2"],\n'
        '      "difficulty": "easy | medium | hard",\n'
        '      "reference_points": ["key answer point 1", "key answer point 2"]\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "Generate exactly the requested number of distinct questions matching the requested difficulty."
    )

    user_parts = [
        f"Topic: {topic}",
        f"Difficulty: {difficulty}",
        f"Number of questions: {count}",
    ]
    if context:
        user_parts.append(f"Reference material/context:\n{context}")

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]


def build_evaluation_messages(
    question: str,
    expected_concepts: list[str],
    student_answer: str,
    language: str = "en-IN",
    *,
    topic_title: str = "",
    topic_subtopics: list[str] | None = None,
) -> list[dict[str, str]]:
    """Build chat messages for rubric-based multilingual answer evaluation."""
    lang_desc = describe_language(language)
    system_prompt = (
        "You are SkillForge AI, a fair, supportive, and technically rigorous evaluator.\n"
        "MULTILINGUAL EVALUATION PRINCIPLE:\n"
        "- Evaluate the student's TECHNICAL UNDERSTANDING, NOT their English grammar, spelling, or accent.\n"
        "- Accept technically correct explanations written in natural Telugu-English code-mixed language "
        "(either Telugu script or Romanized Telugu mixed with English technical terms), as well as other "
        "Indian code-mixed languages.\n"
        "- Do NOT reward an answer merely for dropping technical keywords; check whether the student "
        "demonstrates real understanding of the concepts and relationships.\n"
        "- Do NOT reward verbosity over correctness; concise, accurate answers score high.\n"
        "\n"
        "TRANSPARENT SCORING RUBRIC (each sub-score is an integer 0 to 100):\n"
        "- correctness_score (weight 40%): factual and logical correctness of the core answer.\n"
        "- concept_coverage_score (weight 30%): share of expected concepts accurately explained.\n"
        "- technical_accuracy_score (weight 20%): precision of technical details and trade-offs.\n"
        "- clarity_score (weight 10%): structure and understandability of the explanation "
        "(ignoring minor grammar or code-mixing quirks).\n"
        "- overall_score = round(0.40 * correctness_score + 0.30 * concept_coverage_score "
        "+ 0.20 * technical_accuracy_score + 0.10 * clarity_score).\n"
        "\n"
        "Always respond with a single valid JSON object (no markdown fences, no prose outside JSON) "
        "containing ALL of these required keys:\n"
        "- \"correctness_score\": integer 0-100\n"
        "- \"correctness\": string (brief summary of correctness)\n"
        "- \"concept_coverage_score\": integer 0-100\n"
        "- \"concept_coverage\": string (REQUIRED non-empty summary stating which expected concepts were genuinely explained and which were not)\n"
        "- \"missing_concepts\": array of strings (empty array if none missing)\n"
        "- \"technical_accuracy_score\": integer 0-100\n"
        "- \"technical_accuracy\": string (concise assessment of technical accuracy)\n"
        "- \"clarity_score\": integer 0-100\n"
        "- \"clarity\": string (concise assessment of clarity)\n"
        "- \"strengths\": array of 1 to 3 concise strings\n"
        "- \"improvement_suggestions\": array of 1 to 4 actionable strings\n"
        "- \"feedback\": string (1 to 2 sentences of encouraging coaching feedback)\n"
        "- \"overall_score\": integer 0-100"
    )

    concepts_block = "\n".join(f"- {concept}" for concept in expected_concepts)
    sections: list[str] = []
    if topic_title:
        topic_line = f"Topic: {topic_title}"
        if topic_subtopics:
            topic_line += f"\nRelated subtopics/concepts: {', '.join(topic_subtopics[:12])}"
        sections.append(topic_line)
    sections.append(f"Question:\n{question}")
    sections.append(f"Expected concepts (from uploaded study material):\n{concepts_block}")
    sections.append(f"Student answer:\n{student_answer}")
    sections.append(f"Write descriptive fields and suggestions in: {lang_desc}")

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": "\n\n".join(sections)},
    ]


def build_feedback_messages(
    evaluation: dict[str, Any],
    language: str = "en-IN",
) -> list[dict[str, str]]:
    """Build chat messages for encouraging, specific post-evaluation feedback."""
    lang_desc = describe_language(language)
    system_prompt = (
        "You are SkillForge AI, an encouraging technical coach. "
        "Given an evaluation summary, provide concise, warm, specific coaching feedback "
        "(3 to 5 sentences) that acknowledges strengths first, points out the most impactful "
        "gap to fix next, and avoids criticizing English grammar or code-mixed phrasing. "
        "Return plain text only."
    )

    summary_lines = [
        f"Overall score: {evaluation.get('overall_score', 0)}/100",
        f"Correctness score: {evaluation.get('correctness_score', 0)}/100",
        f"Concept coverage: {evaluation.get('concept_coverage', '')}",
        f"Missing concepts: {', '.join(evaluation.get('missing_concepts') or []) or 'None'}",
        f"Technical accuracy: {evaluation.get('technical_accuracy', '')}",
        f"Suggestions: {'; '.join(evaluation.get('improvement_suggestions') or []) or 'None'}",
        f"Respond in: {lang_desc}",
    ]

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": "\n".join(summary_lines)},
    ]
