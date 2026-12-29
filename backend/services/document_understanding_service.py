"""Chunked Sarvam 105B document understanding engine for uploaded PDFs."""

from __future__ import annotations

import json
from typing import Any

from backend.extensions import db
from backend.models.learning import LearningMaterial
from backend.services.llm_service import (
    ALLOWED_DIFFICULTIES,
    _call_chat_completions_v2,
    _parse_json_object,
)
from backend.services.sarvam_client import (
    SarvamInvalidResponseError,
    SarvamServiceError,
    SarvamValidationError,
)

MAX_CHUNK_CHARS = 4500
MAX_CHUNKS_TO_ANALYZE = 6


def _chunk_pages(pages: list[dict[str, Any]], max_chars: int = MAX_CHUNK_CHARS) -> tuple[list[dict[str, Any]], bool]:
    """Group extracted pages into bounded chunks preserving page ordering."""
    chunks: list[dict[str, Any]] = []
    current_lines: list[str] = []
    current_pages: list[int] = []
    current_len = 0
    truncated = False

    for page_obj in pages:
        text = str(page_obj.get("text") or "").strip()
        if not text:
            continue
        page_num = int(page_obj.get("page", 0))

        # Slice unusually dense individual pages cleanly.
        segments = [text[i : i + max_chars - 64] for i in range(0, len(text), max_chars - 64)]
        for seg in segments:
            entry = f"[Page {page_num}]\n{seg}"
            if current_lines and current_len + len(entry) > max_chars:
                chunks.append(
                    {
                        "page_range": f"{current_pages[0]}-{current_pages[-1]}",
                        "text": "\n\n".join(current_lines),
                    }
                )
                if len(chunks) >= MAX_CHUNKS_TO_ANALYZE:
                    truncated = True
                    return chunks, truncated
                current_lines = []
                current_pages = []
                current_len = 0
            current_lines.append(entry)
            if not current_pages or current_pages[-1] != page_num:
                current_pages.append(page_num)
            current_len += len(entry) + 2

    if current_lines and len(chunks) < MAX_CHUNKS_TO_ANALYZE:
        chunks.append(
            {
                "page_range": f"{current_pages[0]}-{current_pages[-1]}",
                "text": "\n\n".join(current_lines),
            }
        )

    return chunks, truncated


def _clean_str_list(value: Any, *, limit: int = 12) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        if isinstance(item, str):
            stripped = item.strip()
            if stripped and stripped not in out:
                out.append(stripped)
        if len(out) >= limit:
            break
    return out


def _validate_structure(raw: dict[str, Any], fallback_title: str) -> dict[str, Any]:
    """Validate and normalize document outline JSON returned by Sarvam 105B."""
    title = str(raw.get("title") or fallback_title).strip()[:200] or fallback_title
    subject = str(raw.get("subject") or "General").strip()[:120] or "General"

    raw_chapters = raw.get("chapters")
    if not isinstance(raw_chapters, list) or not raw_chapters:
        raise SarvamInvalidResponseError(
            "Document analysis did not return any identifiable chapters or sections."
        )

    chapters: list[dict[str, Any]] = []
    for idx, ch in enumerate(raw_chapters, start=1):
        if not isinstance(ch, dict):
            continue
        ch_title = str(ch.get("title") or "").strip()[:200]
        if not ch_title:
            continue
        ch_topics: list[dict[str, Any]] = []
        raw_topics = ch.get("topics")
        if isinstance(raw_topics, list):
            for t_idx, topic in enumerate(raw_topics, start=1):
                if not isinstance(topic, dict):
                    continue
                t_title = str(topic.get("title") or "").strip()[:200]
                if not t_title:
                    continue
                diff = str(topic.get("difficulty") or "medium").strip().lower()
                if diff not in ALLOWED_DIFFICULTIES:
                    diff = "medium"
                ch_topics.append(
                    {
                        "order_index": t_idx,
                        "title": t_title,
                        "subtopics": _clean_str_list(topic.get("subtopics"), limit=10),
                        "important_concepts": _clean_str_list(
                            topic.get("important_concepts"), limit=10
                        ),
                        "prerequisites": _clean_str_list(topic.get("prerequisites"), limit=8),
                        "difficulty": diff,
                        "inferred": bool(topic.get("inferred", False)),
                    }
                )
        chapters.append(
            {
                "order_index": idx,
                "title": ch_title,
                "summary": str(ch.get("summary") or "").strip()[:500],
                "page_range": str(ch.get("page_range") or "").strip()[:40],
                "topics": ch_topics,
                "inferred": bool(ch.get("inferred", False)),
            }
        )

    if not chapters:
        raise SarvamInvalidResponseError(
            "Document analysis produced no valid chapter entries."
        )

    sequence = _clean_str_list(raw.get("suggested_learning_sequence"), limit=25)
    if not sequence:
        sequence = [t["title"] for ch in chapters for t in ch["topics"]][:25]

    return {
        "title": title,
        "subject": subject,
        "chapters": chapters,
        "important_concepts": _clean_str_list(raw.get("important_concepts"), limit=20),
        "prerequisites": _clean_str_list(raw.get("prerequisites"), limit=12),
        "suggested_learning_sequence": sequence,
        "uncertain_or_inferred": _clean_str_list(raw.get("uncertain_or_inferred"), limit=12),
    }


def _analyze_chunk(chunk_text: str, page_range: str, fallback_title: str) -> dict[str, Any]:
    system_prompt = (
        "You are SkillForge AI, a careful curriculum analyst. "
        "Analyze ONLY the provided document excerpt. Do NOT invent chapters or concepts "
        "that are not supported by the text. Preserve chapter ordering as it appears. "
        "If any title or grouping is inferred due to missing headings, mark \"inferred\": true.\n"
        "Respond with a single valid JSON object (no markdown fences) with this exact shape:\n"
        "{\n"
        '  "title": "string",\n'
        '  "subject": "string",\n'
        '  "chapters": [\n'
        "    {\n"
        '      "title": "string",\n'
        '      "summary": "string",\n'
        '      "page_range": "string",\n'
        '      "inferred": false,\n'
        '      "topics": [\n'
        "        {\n"
        '          "title": "string",\n'
        '          "subtopics": ["string"],\n'
        '          "important_concepts": ["string"],\n'
        '          "prerequisites": ["string"],\n'
        '          "difficulty": "easy | medium | hard",\n'
        '          "inferred": false\n'
        "        }\n"
        "      ]\n"
        "    }\n"
        "  ],\n"
        '  "important_concepts": ["string"],\n'
        '  "prerequisites": ["string"],\n'
        '  "suggested_learning_sequence": ["string"],\n'
        '  "uncertain_or_inferred": ["string"]\n'
        "}"
    )
    user_prompt = (
        f"Fallback document title: {fallback_title}\n"
        f"Excerpt page range: {page_range}\n\n"
        f"Document excerpt:\n{chunk_text}"
    )
    raw = _call_chat_completions_v2(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.2,
        max_tokens=2048,
        expect_json=True,
    )
    return _validate_structure(_parse_json_object(raw), fallback_title)


def _merge_chunk_outlines(
    chunk_outlines: list[dict[str, Any]],
    fallback_title: str,
) -> dict[str, Any]:
    system_prompt = (
        "You are SkillForge AI. Merge the ordered section-level outlines below into one coherent "
        "document outline. Preserve chapter ordering, deduplicate overlapping headings, "
        "and do NOT invent chapters or concepts absent from the input outlines.\n"
        "Respond with a single valid JSON object matching the exact keys: "
        "title, subject, chapters (each with title, summary, page_range, inferred, topics), "
        "important_concepts, prerequisites, suggested_learning_sequence, uncertain_or_inferred."
    )
    raw = _call_chat_completions_v2(
        [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": json.dumps(
                    {"fallback_title": fallback_title, "section_outlines": chunk_outlines},
                    ensure_ascii=False,
                ),
            },
        ],
        temperature=0.2,
        max_tokens=2200,
        expect_json=True,
    )
    return _validate_structure(_parse_json_object(raw), fallback_title)


def analyze_material(material: LearningMaterial) -> dict[str, Any]:
    """Run chunked Sarvam 105B understanding on a LearningMaterial and persist results."""
    if material.ocr_required:
        raise SarvamValidationError(
            "This PDF appears to be scanned and requires OCR before analysis."
        )

    pages = material.get_pages()
    total_text = "".join(str(p.get("text") or "").strip() for p in pages)
    if len(total_text) < 40:
        material.processing_status = "failed"
        material.ocr_required = True
        material.processing_error = "Insufficient extractable text found in this PDF. OCR is required."
        db.session.commit()
        raise SarvamValidationError(material.processing_error)

    chunks, truncated = _chunk_pages(pages)
    if not chunks:
        raise SarvamValidationError("No readable text chunks could be created from this PDF.")

    material.processing_status = "processing"
    material.processing_error = None
    db.session.commit()

    try:
        chunk_outlines = [
            _analyze_chunk(chunk["text"], chunk["page_range"], material.title)
            for chunk in chunks
        ]
        if len(chunk_outlines) == 1:
            outline = chunk_outlines[0]
        else:
            outline = _merge_chunk_outlines(chunk_outlines, material.title)

        outline["chunks_analyzed"] = len(chunks)
        outline["truncated"] = truncated
        if truncated:
            notes = list(outline.get("uncertain_or_inferred") or [])
            notes.append(
                f"Document was large; analysis covered the first {MAX_CHUNKS_TO_ANALYZE} text chunks."
            )
            outline["uncertain_or_inferred"] = notes

        material.subject = outline["subject"]
        material.structure_json = json.dumps(outline, ensure_ascii=False)
        material.processing_status = "completed"
        material.processing_error = None
        db.session.commit()
        return outline
    except SarvamServiceError as exc:
        material.processing_status = "failed"
        material.processing_error = exc.message
        db.session.commit()
        raise
    except Exception:
        material.processing_status = "failed"
        material.processing_error = "Unexpected error while analyzing this document."
        db.session.commit()
        raise
