"""
Ingestion quality validator.
Checks extracted documents and chunks for common failure modes before indexing.
"""

import hashlib
import re
from dataclasses import dataclass, field
from typing import List

from app.ingestion.parsers import ParsedDocument
from app.core.logging import get_logger

logger = get_logger(__name__)

# Thresholds
MIN_TEXT_LENGTH = 50  # bytes — skip truly empty docs
MAX_GARBLED_RATIO = 0.3  # max ratio of non-ASCII chars that signals bad OCR
MIN_WORD_COUNT = 10  # minimum words in full text
MAX_CHUNK_TOKEN_EXPLOSION = 5  # if average chunk tokens > 5x target, warn


@dataclass
class ValidationResult:
    is_valid: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def validate_ingestion(
    parsed: ParsedDocument,
    document_id: str = "",
    expected_hash: str = "",
) -> ValidationResult:
    """
    Run all quality checks on a parsed document.
    Returns ValidationResult with is_valid flag, errors, and warnings.
    """
    errors: List[str] = []
    warnings: List[str] = []

    # ── 1. Empty extraction check ─────────────────────────────────────────────
    if not parsed.full_text or len(parsed.full_text.strip()) < MIN_TEXT_LENGTH:
        errors.append(
            f"Extracted text is too short ({len(parsed.full_text)} chars). "
            "Possible empty or image-only document."
        )

    # ── 2. Word count check ───────────────────────────────────────────────────
    word_count = len(parsed.full_text.split())
    if word_count < MIN_WORD_COUNT:
        errors.append(
            f"Document has only {word_count} words. Likely a parsing failure."
        )

    # ── 3. Garbled OCR / encoding check ──────────────────────────────────────
    sample = parsed.full_text[:2000]
    non_ascii = sum(1 for c in sample if ord(c) > 127)
    garbled_ratio = non_ascii / max(len(sample), 1)
    if garbled_ratio > MAX_GARBLED_RATIO:
        warnings.append(
            f"High non-ASCII ratio ({garbled_ratio:.1%}). "
            "Possible garbled OCR or encoding issue."
        )

    # ── 4. Duplicate content hash check ──────────────────────────────────────
    if expected_hash and parsed.content_hash != expected_hash:
        warnings.append(
            f"Content hash mismatch: expected {expected_hash[:16]}…, "
            f"got {parsed.content_hash[:16]}…. Re-ingestion may have changed content."
        )

    # ── 5. Parse error check ──────────────────────────────────────────────────
    if parsed.parse_errors:
        if len(parsed.parse_errors) > 3:
            errors.append(
                f"Too many parse errors ({len(parsed.parse_errors)}): "
                + "; ".join(parsed.parse_errors[:3])
            )
        else:
            for err in parsed.parse_errors:
                warnings.append(f"Parse error: {err}")

    # ── 6. Missing metadata check ─────────────────────────────────────────────
    if not parsed.title:
        warnings.append("Document has no title. Will use filename as title.")

    # ── 7. Section quality check ──────────────────────────────────────────────
    if parsed.sections:
        empty_sections = [s for s in parsed.sections if not s.text.strip()]
        if empty_sections:
            warnings.append(f"{len(empty_sections)} sections have empty text.")

        # Check for all sections being one giant block (poor structure)
        if len(parsed.sections) == 1 and len(parsed.full_text) > 10000:
            warnings.append(
                "Document has only 1 section but is large. "
                "Consider improving parser to extract headings."
            )

    # ── 8. Repetitive content detection ──────────────────────────────────────
    # Check if document is mostly repeated boilerplate
    lines = [l.strip() for l in parsed.full_text.splitlines() if l.strip()]
    if lines:
        unique_lines = set(lines)
        repetition_ratio = 1 - (len(unique_lines) / len(lines))
        if repetition_ratio > 0.5 and len(lines) > 20:
            warnings.append(
                f"High line repetition ratio ({repetition_ratio:.0%}). "
                "Document may contain boilerplate or repeated headers."
            )

    is_valid = len(errors) == 0
    if not is_valid:
        logger.error(
            "Document validation failed", document_id=document_id, errors=errors
        )
    elif warnings:
        logger.warning(
            "Document validation warnings", document_id=document_id, warnings=warnings
        )

    return ValidationResult(is_valid=is_valid, errors=errors, warnings=warnings)
