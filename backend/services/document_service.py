"""Safe PDF upload validation, storage, deletion, and page-by-page text extraction."""

from __future__ import annotations

import io
import json
import re
import uuid
from pathlib import Path
from typing import Any

from flask import current_app
from pypdf import PdfReader
from pypdf.errors import PdfReadError, PdfStreamError
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from backend.extensions import db
from backend.models.learning import LearningMaterial
from backend.services.sarvam_client import SarvamValidationError

PDF_MAGIC_HEADER = b"%PDF-"
ALLOWED_PDF_MIME_TYPES = frozenset(
    {"application/pdf", "application/x-pdf", "application/octet-stream"}
)
MAX_PDF_PAGES = 500
MIN_EXTRACTABLE_CHARS = 40
MAX_ORIGINAL_FILENAME_LEN = 200

_STOP_WORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
        "into", "about", "what", "when", "where", "which", "how", "why", "does",
        "your", "have", "has", "had", "not", "but", "can", "will", "should",
        "their", "there", "these", "those", "also", "more", "some", "such",
    }
)
_WORD_RE = re.compile(r"[a-zA-Z0-9]{2,}")


def _get_upload_dir() -> Path:
    upload_dir = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)
    return upload_dir


def resolve_safe_storage_path(internal_filename: str) -> Path:
    """Resolve an internal filename strictly within UPLOAD_FOLDER (anti-traversal)."""
    if not internal_filename or "/" in internal_filename or "\\" in internal_filename:
        raise SarvamValidationError("Invalid stored filename.")
    upload_dir = _get_upload_dir()
    candidate = (upload_dir / internal_filename).resolve()
    if not candidate.is_relative_to(upload_dir):
        raise SarvamValidationError("Unsafe file path detected.")
    return candidate


def _validate_pdf_upload(file_storage: Any) -> tuple[str, int, bytes]:
    """Validate uploaded PDF extension, MIME type, signature, size, and non-empty body."""
    if not isinstance(file_storage, FileStorage):
        raise SarvamValidationError("A PDF file upload is required.")

    raw_name = (file_storage.filename or "").strip()
    if not raw_name:
        raise SarvamValidationError("Uploaded PDF must have a valid filename.")

    safe_original = secure_filename(raw_name)
    if not safe_original:
        raise SarvamValidationError("Uploaded PDF filename is invalid.")
    if Path(safe_original).suffix.lower() != ".pdf":
        raise SarvamValidationError("Only PDF (.pdf) study materials are supported.")

    mime_type = (file_storage.mimetype or "").split(";")[0].strip().lower()
    if mime_type and mime_type not in ALLOWED_PDF_MIME_TYPES:
        raise SarvamValidationError(
            f"Unsupported MIME type '{mime_type}'. Please upload a valid PDF document."
        )

    max_size = int(current_app.config.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024))
    file_storage.stream.seek(0)
    raw_bytes = file_storage.stream.read(max_size + 1)

    if not raw_bytes:
        raise SarvamValidationError("Uploaded PDF file is empty.")
    if len(raw_bytes) > max_size:
        max_mb = max(1, max_size // (1024 * 1024))
        raise SarvamValidationError(
            f"PDF exceeds the maximum allowed upload size of {max_mb} MB."
        )
    if not raw_bytes.lstrip()[:16].startswith(PDF_MAGIC_HEADER):
        raise SarvamValidationError(
            "File signature does not match a valid PDF document."
        )

    if len(safe_original) > MAX_ORIGINAL_FILENAME_LEN:
        safe_original = safe_original[: MAX_ORIGINAL_FILENAME_LEN - 4] + ".pdf"

    return safe_original, len(raw_bytes), raw_bytes


def extract_pdf_pages(raw_bytes: bytes) -> dict[str, Any]:
    """Extract text page by page from PDF bytes using pypdf.

    Returns dict with keys: page_count, char_count, pages, ocr_required,
    empty_pages, extraction_warnings.
    Raises SarvamValidationError for corrupted, encrypted, or excessively large PDFs.
    """
    try:
        reader = PdfReader(io.BytesIO(raw_bytes), strict=False)
    except (PdfReadError, PdfStreamError, ValueError, OSError) as exc:
        raise SarvamValidationError(
            "This PDF appears to be corrupted or unreadable."
        ) from exc
    except Exception as exc:
        raise SarvamValidationError(
            "Could not open the uploaded PDF document."
        ) from exc

    if reader.is_encrypted:
        raise SarvamValidationError(
            "Encrypted or password-protected PDFs are not supported. Please upload an unlocked PDF."
        )

    try:
        total_pages = len(reader.pages)
    except Exception as exc:
        raise SarvamValidationError(
            "Could not read page metadata from this PDF."
        ) from exc

    if total_pages <= 0:
        raise SarvamValidationError("Uploaded PDF contains no pages.")
    if total_pages > MAX_PDF_PAGES:
        raise SarvamValidationError(
            f"PDF has {total_pages} pages, exceeding the limit of {MAX_PDF_PAGES} pages."
        )

    pages: list[dict[str, Any]] = []
    empty_pages: list[int] = []
    warnings: list[str] = []
    total_chars = 0

    for idx, page in enumerate(reader.pages, start=1):
        try:
            text = (page.extract_text() or "").strip()
        except Exception:
            text = ""
            warnings.append(f"Page {idx} could not be extracted.")
        if not text:
            empty_pages.append(idx)
        else:
            total_chars += len(text)
        pages.append({"page": idx, "text": text})

    alnum_count = sum(1 for p in pages for ch in p["text"] if ch.isalnum())
    ocr_required = alnum_count < MIN_EXTRACTABLE_CHARS

    return {
        "page_count": total_pages,
        "char_count": total_chars,
        "pages": pages,
        "empty_pages": empty_pages,
        "ocr_required": ocr_required,
        "extraction_warnings": warnings,
    }


def save_uploaded_material(
    *,
    user_id: int,
    file_storage: FileStorage,
    title: str | None = None,
    language: str = "en-IN",
) -> LearningMaterial:
    """Validate, store on disk with a safe UUID filename, extract text, and persist."""
    safe_original, file_size, raw_bytes = _validate_pdf_upload(file_storage)

    # Validate PDF structure & extract page-by-page text before persisting file to disk.
    extraction = extract_pdf_pages(raw_bytes)

    internal_name = f"{uuid.uuid4().hex}.pdf"
    target_path = resolve_safe_storage_path(internal_name)

    resolved_title = (title or "").strip()
    if not resolved_title:
        resolved_title = Path(safe_original).stem.replace("_", " ").replace("-", " ").strip() or "Untitled Material"
    resolved_title = resolved_title[:200]
    resolved_language = (language or "en-IN").strip()[:32] or "en-IN"

    ocr_required = bool(extraction["ocr_required"])
    status = "failed" if ocr_required else "uploaded"
    error_message = (
        "This PDF appears to be scanned or contains no extractable text. OCR is required before processing."
        if ocr_required
        else None
    )

    try:
        target_path.write_bytes(raw_bytes)
        material = LearningMaterial(
            user_id=user_id,
            title=resolved_title,
            original_filename=safe_original,
            internal_filename=internal_name,
            mime_type="application/pdf",
            file_size=file_size,
            page_count=extraction["page_count"],
            char_count=extraction["char_count"],
            language=resolved_language,
            processing_status=status,
            processing_error=error_message,
            ocr_required=ocr_required,
            extracted_text_json=json.dumps(extraction["pages"], ensure_ascii=False),
        )
        db.session.add(material)
        db.session.commit()
        return material
    except Exception:
        db.session.rollback()
        if target_path.exists():
            try:
                target_path.unlink()
            except OSError:
                pass
        raise


def delete_stored_file(internal_filename: str) -> None:
    """Safely remove the physical PDF file inside UPLOAD_FOLDER if it exists."""
    try:
        target_path = resolve_safe_storage_path(internal_filename)
    except SarvamValidationError:
        return
    if target_path.exists() and target_path.is_file():
        try:
            target_path.unlink()
        except OSError:
            pass


def delete_material_record(material: LearningMaterial) -> None:
    """Delete a LearningMaterial (cascading children) and remove its physical file."""
    internal_name = material.internal_filename
    try:
        db.session.delete(material)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    delete_stored_file(internal_name)


def _tokenize_keywords(text: str) -> set[str]:
    return {
        token.lower()
        for token in _WORD_RE.findall(text or "")
        if token.lower() not in _STOP_WORDS
    }


def retrieve_relevant_context(
    pages: list[dict[str, Any]],
    topic: str,
    description: str = "",
    *,
    max_chars: int = 5000,
) -> dict[str, Any]:
    """Retrieve the most relevant extracted pages locally using keyword overlap.

    Returns dict with keys: context_text, matched_pages, has_sufficient_context.
    """
    non_empty = [
        p for p in pages if isinstance(p, dict) and str(p.get("text") or "").strip()
    ]
    if not non_empty:
        return {
            "context_text": "",
            "matched_pages": [],
            "has_sufficient_context": False,
        }

    topic_lower = (topic or "").strip().lower()
    query_tokens = _tokenize_keywords(f"{topic} {description}")

    scored: list[tuple[float, dict[str, Any]]] = []
    for page_obj in non_empty:
        page_text = str(page_obj.get("text") or "")
        page_lower = page_text.lower()
        page_tokens = _tokenize_keywords(page_text)
        overlap = len(query_tokens & page_tokens) if query_tokens else 0
        phrase_bonus = 3.0 if (topic_lower and topic_lower in page_lower) else 0.0
        score = overlap + phrase_bonus
        scored.append((score, page_obj))

    scored.sort(key=lambda pair: (-pair[0], int(pair[1].get("page", 0))))
    best_score = scored[0][0]
    has_sufficient_context = best_score >= 2.0 or (
        bool(topic_lower) and best_score >= 1.0 and len(query_tokens) <= 1
    )

    selected_chunks: list[str] = []
    matched_pages: list[int] = []
    used_chars = 0

    for score, page_obj in scored:
        if score <= 0 and selected_chunks:
            break
        page_num = int(page_obj.get("page", 0))
        page_text = str(page_obj.get("text") or "").strip()
        snippet = f"[Page {page_num}]\n{page_text}"
        remaining = max_chars - used_chars
        if remaining <= 120:
            break
        if len(snippet) > remaining:
            snippet = snippet[:remaining].rstrip() + "..."
        selected_chunks.append(snippet)
        matched_pages.append(page_num)
        used_chars += len(snippet) + 2

    if not has_sufficient_context:
        # Still do not fabricate matches; keep context empty or mark clearly insufficient.
        matched_pages = []
        context_text = ""
    else:
        context_text = "\n\n".join(selected_chunks)

    return {
        "context_text": context_text,
        "matched_pages": sorted(matched_pages),
        "has_sufficient_context": has_sufficient_context,
    }
