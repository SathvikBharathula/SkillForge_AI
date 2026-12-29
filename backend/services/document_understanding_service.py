"""Chunked Sarvam 105B document understanding engine for uploaded PDFs."""

from __future__ import annotations

import json
import logging
from typing import Any

from flask import current_app, has_app_context

from backend.extensions import db
from backend.models.learning import LearningMaterial
from backend.services.llm_service import (
    ALLOWED_DIFFICULTIES,
    _call_json_chat_v2,
)
from backend.services.sarvam_client import (
    SarvamAuthError,
    SarvamConfigError,
    SarvamInvalidResponseError,
    SarvamServiceError,
    SarvamValidationError,
)

logger = logging.getLogger(__name__)

# Sized so multi-unit exam notes (e.g. 22 pages / ~40K chars) are analyzed fully.
MAX_CHUNK_CHARS = 7500
MAX_CHUNKS_TO_ANALYZE = 8

_WRAPPER_KEYS = (
    "document_analysis",
    "document_structure",
    "analysis",
    "outline",
    "document",
    "result",
    "data",
)
_SECTION_LIST_KEYS = (
    "chapters",
    "units",
    "sections",
    "modules",
    "major_chapters",
    "major_sections",
    "table_of_contents",
)
_TITLE_KEYS = (
    "title",
    "name",
    "heading",
    "unit_title",
    "chapter_title",
    "section_title",
    "topic_title",
    "topic",
)
_TOPIC_LIST_KEYS = (
    "topics",
    "subsections",
    "sub_sections",
    "lessons",
    "items",
    "subtopics",
)


def _log_structure_diagnostic(
    reason: str,
    raw: dict[str, Any] | None = None,
    *,
    chapter_count: int = 0,
    section_count: int = 0,
    chunk_count: int = 0,
    page_range: str = "",
) -> None:
    """Log safe structural metadata without API keys or document text."""
    keys = sorted(str(k) for k in raw.keys())[:25] if isinstance(raw, dict) else []
    active_logger = current_app.logger if has_app_context() else logger
    active_logger.warning(
        "Document structure diagnostic | reason=%s page_range=%s chunks=%d chapters=%d sections=%d keys=%s",
        reason,
        page_range or "n/a",
        chunk_count,
        chapter_count,
        section_count,
        keys,
    )


def _chunk_pages(
    pages: list[dict[str, Any]],
    max_chars: int = MAX_CHUNK_CHARS,
) -> tuple[list[dict[str, Any]], bool]:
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
        text = ""
        if isinstance(item, str):
            text = item.strip()
        elif isinstance(item, dict):
            text = _extract_title(item, max_len=160)
        if text and text not in out:
            out.append(text)
        if len(out) >= limit:
            break
    return out


def _extract_title(obj: dict[str, Any], *, max_len: int = 200) -> str:
    for key in _TITLE_KEYS:
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()[:max_len]
    return ""


def _unwrap_response_dict(raw: dict[str, Any]) -> dict[str, Any]:
    """Unwrap common outer container objects returned by LLMs."""
    current = raw
    for _ in range(2):
        if any(isinstance(current.get(k), list) for k in _SECTION_LIST_KEYS):
            return current
        unwrapped = None
        for wrapper_key in _WRAPPER_KEYS:
            candidate = current.get(wrapper_key)
            if isinstance(candidate, dict):
                unwrapped = candidate
                break
        if unwrapped is None:
            return current
        current = unwrapped
    return current


def _extract_raw_sections(data: dict[str, Any]) -> tuple[list[Any], str]:
    """Locate chapter/unit/section arrays under supported schema keys."""
    for key in _SECTION_LIST_KEYS:
        value = data.get(key)
        if isinstance(value, list) and value:
            return value, key
        if isinstance(value, dict) and value:
            # Handle dict-keyed outlines e.g. {"UNIT IV": {"topics": [...]}}
            converted = []
            for heading, detail in value.items():
                if isinstance(detail, dict):
                    entry = dict(detail)
                    entry.setdefault("title", str(heading))
                    converted.append(entry)
                elif isinstance(detail, list):
                    converted.append({"title": str(heading), "topics": detail})
            if converted:
                return converted, key

    # Fallback: check "outline" if it is directly a list.
    outline_val = data.get("outline")
    if isinstance(outline_val, list) and outline_val:
        return outline_val, "outline"

    return [], ""


def _normalize_topic(raw_topic: Any, order_index: int) -> dict[str, Any] | None:
    if isinstance(raw_topic, str):
        t_title = raw_topic.strip()[:200]
        if not t_title:
            return None
        return {
            "order_index": order_index,
            "title": t_title,
            "subtopics": [],
            "important_concepts": [],
            "prerequisites": [],
            "difficulty": "medium",
            "inferred": False,
        }

    if not isinstance(raw_topic, dict):
        return None

    t_title = _extract_title(raw_topic)
    if not t_title:
        return None

    diff = str(raw_topic.get("difficulty") or "medium").strip().lower()
    if diff not in ALLOWED_DIFFICULTIES:
        diff = "medium"

    return {
        "order_index": order_index,
        "title": t_title,
        "subtopics": _clean_str_list(raw_topic.get("subtopics"), limit=12),
        "important_concepts": _clean_str_list(
            raw_topic.get("important_concepts") or raw_topic.get("concepts"),
            limit=12,
        ),
        "prerequisites": _clean_str_list(raw_topic.get("prerequisites"), limit=8),
        "difficulty": diff,
        "inferred": bool(raw_topic.get("inferred", False)),
    }


def _collect_section_entries(raw_items: list[Any], parent_unit: str = "") -> list[dict[str, Any]]:
    """Normalize flat or nested unit->chapter->topic entries while preserving order."""
    normalized: list[dict[str, Any]] = []

    for item in raw_items:
        if isinstance(item, str):
            ch_title = item.strip()[:200]
            if not ch_title:
                continue
            normalized.append(
                {
                    "title": ch_title,
                    "unit_title": parent_unit,
                    "summary": "",
                    "page_range": "",
                    "topics": [],
                    "inferred": False,
                }
            )
            continue

        if not isinstance(item, dict):
            continue

        item_title = _extract_title(item)
        nested_chapters = None
        for nested_key in ("chapters", "sections", "modules"):
            candidate = item.get(nested_key)
            if isinstance(candidate, list) and candidate:
                nested_chapters = candidate
                break

        raw_topics: list[Any] = []
        for t_key in _TOPIC_LIST_KEYS:
            candidate = item.get(t_key)
            if isinstance(candidate, list) and candidate:
                raw_topics = candidate
                break

        # If this is a Unit containing nested chapters/sections, recurse cleanly
        # while attaching the parent unit title so hierarchy is preserved.
        if nested_chapters is not None and not raw_topics:
            unit_label = item_title or parent_unit
            child_entries = _collect_section_entries(nested_chapters, parent_unit=unit_label)
            normalized.extend(child_entries)
            continue

        if not item_title:
            continue

        topics: list[dict[str, Any]] = []
        for raw_t in raw_topics:
            t_norm = _normalize_topic(raw_t, len(topics) + 1)
            if t_norm is not None:
                topics.append(t_norm)

        # Preserve nested chapters alongside direct topics if both exist.
        if nested_chapters is not None:
            for sub in _collect_section_entries(nested_chapters, parent_unit=item_title):
                if sub["topics"]:
                    topics.extend(
                        _normalize_topic(t, len(topics) + i + 1)
                        for i, t in enumerate(sub["topics"])
                    )
                else:
                    t_norm = _normalize_topic(sub["title"], len(topics) + 1)
                    if t_norm is not None:
                        topics.append(t_norm)
            topics = [t for t in topics if t is not None]
            for idx, t in enumerate(topics, start=1):
                t["order_index"] = idx

        display_title = (
            f"{parent_unit} — {item_title}"[:200]
            if parent_unit and parent_unit.lower() not in item_title.lower()
            else item_title
        )
        normalized.append(
            {
                "title": display_title,
                "unit_title": parent_unit,
                "summary": str(item.get("summary") or item.get("description") or "").strip()[:500],
                "page_range": str(item.get("page_range") or item.get("pages") or "").strip()[:40],
                "topics": topics,
                "inferred": bool(item.get("inferred", False)),
            }
        )

    return normalized


def _validate_structure(
    raw: dict[str, Any],
    fallback_title: str,
    *,
    page_range: str = "",
    chunk_count: int = 1,
) -> dict[str, Any]:
    """Validate and normalize document outline JSON returned by Sarvam 105B."""
    if not isinstance(raw, dict):
        _log_structure_diagnostic(
            "non_dict_structure", None, chunk_count=chunk_count, page_range=page_range
        )
        raise SarvamInvalidResponseError(
            "Document analysis did not return any identifiable chapters or sections."
        )

    unwrapped = _unwrap_response_dict(raw)
    title = _extract_title(unwrapped) or fallback_title
    subject = str(unwrapped.get("subject") or unwrapped.get("course") or "General").strip()[:120] or "General"

    raw_sections, source_key = _extract_raw_sections(unwrapped)
    if not raw_sections:
        _log_structure_diagnostic(
            "missing_or_empty_sections",
            unwrapped,
            chapter_count=0,
            section_count=0,
            chunk_count=chunk_count,
            page_range=page_range,
        )
        raise SarvamInvalidResponseError(
            "Document analysis did not return any identifiable chapters or sections."
        )

    chapters = _collect_section_entries(raw_sections)
    if not chapters:
        _log_structure_diagnostic(
            f"no_valid_entries_from_{source_key}",
            unwrapped,
            chapter_count=0,
            section_count=len(raw_sections),
            chunk_count=chunk_count,
            page_range=page_range,
        )
        raise SarvamInvalidResponseError(
            "Document analysis produced no valid chapter entries."
        )

    for idx, ch in enumerate(chapters, start=1):
        ch["order_index"] = idx

    sequence = _clean_str_list(
        unwrapped.get("suggested_learning_sequence") or unwrapped.get("learning_sequence"),
        limit=40,
    )
    if not sequence:
        sequence = [t["title"] for ch in chapters for t in ch["topics"]][:40]
    if not sequence:
        sequence = [ch["title"] for ch in chapters][:40]

    return {
        "title": title,
        "subject": subject,
        "chapters": chapters,
        "important_concepts": _clean_str_list(
            unwrapped.get("important_concepts") or unwrapped.get("concepts"), limit=30
        ),
        "prerequisites": _clean_str_list(unwrapped.get("prerequisites"), limit=15),
        "suggested_learning_sequence": sequence,
        "uncertain_or_inferred": _clean_str_list(unwrapped.get("uncertain_or_inferred"), limit=15),
    }


def _merge_outlines_deterministically(
    outlines: list[dict[str, Any]],
    fallback_title: str,
) -> dict[str, Any]:
    """Deterministically merge ordered chunk outlines without losing valid chapters."""
    title = next(
        (o["title"] for o in outlines if o.get("title") and o["title"] != fallback_title),
        fallback_title,
    )
    subject = next(
        (o["subject"] for o in outlines if o.get("subject") and o["subject"] != "General"),
        outlines[0].get("subject", "General") if outlines else "General",
    )

    merged_chapters: list[dict[str, Any]] = []
    chapter_index_by_key: dict[str, int] = {}
    all_concepts: list[str] = []
    all_prereqs: list[str] = []
    all_seq: list[str] = []
    all_notes: list[str] = []

    for outline in outlines:
        for ch in outline.get("chapters") or []:
            key = ch["title"].strip().lower()
            if key in chapter_index_by_key:
                existing = merged_chapters[chapter_index_by_key[key]]
                if not existing["summary"] and ch.get("summary"):
                    existing["summary"] = ch["summary"]
                existing_topics = {t["title"].strip().lower(): t for t in existing["topics"]}
                for topic in ch.get("topics") or []:
                    t_key = topic["title"].strip().lower()
                    if t_key in existing_topics:
                        target = existing_topics[t_key]
                        target["subtopics"] = _clean_str_list(
                            target["subtopics"] + topic.get("subtopics", []), limit=12
                        )
                        target["important_concepts"] = _clean_str_list(
                            target["important_concepts"] + topic.get("important_concepts", []),
                            limit=12,
                        )
                        target["prerequisites"] = _clean_str_list(
                            target["prerequisites"] + topic.get("prerequisites", []), limit=8
                        )
                    else:
                        new_topic = dict(topic)
                        new_topic["order_index"] = len(existing["topics"]) + 1
                        existing["topics"].append(new_topic)
                        existing_topics[t_key] = new_topic
            else:
                copied_topics = [
                    {**t, "order_index": idx}
                    for idx, t in enumerate(ch.get("topics") or [], start=1)
                ]
                merged_chapters.append(
                    {
                        "order_index": len(merged_chapters) + 1,
                        "title": ch["title"],
                        "unit_title": ch.get("unit_title", ""),
                        "summary": ch.get("summary", ""),
                        "page_range": ch.get("page_range", ""),
                        "topics": copied_topics,
                        "inferred": bool(ch.get("inferred", False)),
                    }
                )
                chapter_index_by_key[key] = len(merged_chapters) - 1

        all_concepts.extend(outline.get("important_concepts") or [])
        all_prereqs.extend(outline.get("prerequisites") or [])
        all_seq.extend(outline.get("suggested_learning_sequence") or [])
        all_notes.extend(outline.get("uncertain_or_inferred") or [])

    return {
        "title": title,
        "subject": subject,
        "chapters": merged_chapters,
        "important_concepts": _clean_str_list(all_concepts, limit=30),
        "prerequisites": _clean_str_list(all_prereqs, limit=15),
        "suggested_learning_sequence": _clean_str_list(all_seq, limit=40)
        or [t["title"] for ch in merged_chapters for t in ch["topics"]][:40],
        "uncertain_or_inferred": _clean_str_list(all_notes, limit=15),
    }


def _analyze_chunk(chunk_text: str, page_range: str, fallback_title: str) -> dict[str, Any]:
    system_prompt = (
        "You are SkillForge AI, a careful curriculum analyst. "
        "Analyze ONLY the provided document excerpt and extract its real structure. "
        "Treat UNIT headings (e.g., UNIT IV, UNIT V), major numbered headings, or bold "
        "section headers as entries in \"chapters\". Do NOT invent chapters or concepts "
        "not present in the text. Preserve exact ordering as it appears. "
        "If any title or grouping is inferred due to missing headings, mark \"inferred\": true.\n"
        "Respond with a single valid JSON object (no markdown fences) with this exact shape:\n"
        "{\n"
        '  "title": "string",\n'
        '  "subject": "string",\n'
        '  "chapters": [\n'
        "    {\n"
        '      "title": "Unit or major chapter heading",\n'
        '      "summary": "1-sentence summary",\n'
        '      "page_range": "string",\n'
        '      "inferred": false,\n'
        '      "topics": [\n'
        "        {\n"
        '          "title": "Topic heading",\n'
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
    return _validate_structure(parsed, fallback_title, page_range=page_range, chunk_count=1)


def _merge_chunk_outlines(
    chunk_outlines: list[dict[str, Any]],
    fallback_title: str,
) -> dict[str, Any]:
    system_prompt = (
        "You are SkillForge AI. Merge the ordered section-level outlines below into one coherent "
        "document outline. Preserve unit/chapter ordering, deduplicate overlapping headings, "
        "and do NOT invent chapters or concepts absent from the input outlines.\n"
        "Respond with a single valid JSON object matching the exact keys: "
        "title, subject, chapters (each with title, summary, page_range, inferred, topics), "
        "important_concepts, prerequisites, suggested_learning_sequence, uncertain_or_inferred."
    )
    try:
        parsed = _call_json_chat_v2(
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
            max_tokens=4096,
            reasoning_effort="none",
            allow_repair_retry=True,
        )
        return _validate_structure(
            parsed,
            fallback_title,
            page_range="merged",
            chunk_count=len(chunk_outlines),
        )
    except SarvamInvalidResponseError:
        _log_structure_diagnostic(
            "merge_llm_fallback_to_deterministic",
            None,
            chapter_count=sum(len(o.get("chapters") or []) for o in chunk_outlines),
            chunk_count=len(chunk_outlines),
            page_range="merged",
        )
        return _merge_outlines_deterministically(chunk_outlines, fallback_title)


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
        chunk_outlines: list[dict[str, Any]] = []
        failed_chunks: list[str] = []
        last_error: SarvamServiceError | None = None

        for chunk in chunks:
            try:
                outline_part = _analyze_chunk(
                    chunk["text"], chunk["page_range"], material.title
                )
                chunk_outlines.append(outline_part)
            except (SarvamConfigError, SarvamAuthError):
                raise
            except SarvamInvalidResponseError as exc:
                failed_chunks.append(chunk["page_range"])
                last_error = exc
                _log_structure_diagnostic(
                    "chunk_skipped_after_invalid_response",
                    None,
                    chunk_count=len(chunks),
                    page_range=chunk["page_range"],
                )

        if not chunk_outlines:
            raise last_error or SarvamInvalidResponseError(
                "Document analysis did not return any identifiable chapters or sections."
            )

        if len(chunk_outlines) == 1:
            outline = chunk_outlines[0]
        else:
            outline = _merge_chunk_outlines(chunk_outlines, material.title)

        outline["chunks_analyzed"] = len(chunks)
        outline["chunks_succeeded"] = len(chunk_outlines)
        outline["failed_chunks"] = failed_chunks
        outline["truncated"] = truncated

        notes = list(outline.get("uncertain_or_inferred") or [])
        if failed_chunks:
            notes.append(
                f"Sections on pages {', '.join(failed_chunks)} could not be fully structured and were skipped."
            )
        if truncated:
            notes.append(
                f"Document was large; analysis covered the first {MAX_CHUNKS_TO_ANALYZE} text chunks."
            )
        outline["uncertain_or_inferred"] = _clean_str_list(notes, limit=15)

        material.subject = outline["subject"]
        material.structure_json = json.dumps(outline, ensure_ascii=False)
        material.processing_status = "completed"
        material.processing_error = None
        db.session.commit()
        return outline
    except SarvamServiceError as exc:
        db.session.rollback()
        material.processing_status = "failed"
        material.processing_error = exc.message
        db.session.commit()
        raise
    except Exception:
        db.session.rollback()
        material.processing_status = "failed"
        material.processing_error = "Unexpected error while analyzing this document."
        db.session.commit()
        raise
