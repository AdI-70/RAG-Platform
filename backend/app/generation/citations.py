"""
Citation extraction and verification.
Parses [Source: doc_id=X, chunk=Y] tags from generated answers
and verifies they correspond to actually-retrieved chunks.
"""

import re
from dataclasses import dataclass, field
from typing import List, Optional, Dict
from app.retrieval.search import RetrievalCandidate
from app.core.logging import get_logger

logger = get_logger(__name__)

# Pattern matching: [Source: doc_id=abc123, chunk=2] or [Source: doc_id=abc123, chunk_id=xyz]
CITATION_PATTERN = re.compile(
    r"\[Source:\s*doc_id=([^\s,\]]+)(?:,\s*chunk(?:_id)?=([^\]]+))?\]",
    re.IGNORECASE,
)


@dataclass
class Citation:
    doc_id: str
    chunk_id: Optional[str]
    text_snippet: str  # first 200 chars of the cited chunk
    section_title: Optional[str]
    page_number: Optional[int]
    verified: bool = False  # True if the cited chunk was in retrieved results


@dataclass
class CitationResult:
    citations: List[Citation]
    is_grounded: bool  # True if at least one verified citation
    citation_precision: float  # ratio of valid citations to total citations
    all_verified: bool  # True if every citation was in retrieval results
    unverified_citations: List[str] = field(default_factory=list)


def extract_and_verify_citations(
    answer_text: str,
    retrieved_chunks: List[RetrievalCandidate],
) -> CitationResult:
    """
    1. Extract all [Source: ...] tags from the answer text
    2. Match each against the actually-retrieved chunks
    3. Compute citation precision (are all cited sources valid?)
    4. Determine groundedness (at least one verified citation for factual answers)

    Args:
        answer_text: Raw LLM output
        retrieved_chunks: Chunks that were passed to the LLM as context

    Returns:
        CitationResult with verified citations and quality metrics
    """
    # Build lookup maps from retrieved chunks
    chunk_by_id: Dict[str, RetrievalCandidate] = {
        c.chunk_id: c for c in retrieved_chunks
    }
    chunk_by_doc: Dict[str, RetrievalCandidate] = {}
    for c in retrieved_chunks:
        chunk_by_doc.setdefault(c.document_id, c)

    matches = CITATION_PATTERN.finditer(answer_text)
    citations: List[Citation] = []
    unverified: List[str] = []

    for match in matches:
        raw_doc_id = match.group(1).strip()
        raw_chunk_id = match.group(2).strip() if match.group(2) else None

        # Try to verify against retrieved chunks
        verified = False
        snippet = ""
        section = None
        page = None

        # Check by chunk_id first, then by doc_id
        if raw_chunk_id and raw_chunk_id in chunk_by_id:
            chunk = chunk_by_id[raw_chunk_id]
            verified = True
            snippet = chunk.text[:200]
            section = chunk.section_title
            page = chunk.page_number
        elif raw_doc_id in chunk_by_doc:
            chunk = chunk_by_doc[raw_doc_id]
            verified = True
            snippet = chunk.text[:200]
            section = chunk.section_title
            page = chunk.page_number
        else:
            unverified.append(
                f"doc_id={raw_doc_id}"
                + (f",chunk={raw_chunk_id}" if raw_chunk_id else "")
            )

        citations.append(
            Citation(
                doc_id=raw_doc_id,
                chunk_id=raw_chunk_id,
                text_snippet=snippet,
                section_title=section,
                page_number=page,
                verified=verified,
            )
        )

    total = len(citations)
    verified_count = sum(1 for c in citations if c.verified)
    citation_precision = verified_count / total if total > 0 else 0.0
    is_grounded = verified_count > 0

    if unverified:
        logger.warning(
            "Unverified citations in answer — LLM cited sources not in retrieved context",
            unverified=unverified,
        )

    return CitationResult(
        citations=citations,
        is_grounded=is_grounded,
        citation_precision=citation_precision,
        all_verified=(len(unverified) == 0),
        unverified_citations=unverified,
    )


def format_sources_section(citations: List[Citation]) -> str:
    """Generate a Sources section appended to the answer."""
    if not citations:
        return ""
    lines = ["\n\n**Sources:**"]
    seen = set()
    for c in citations:
        if c.doc_id in seen:
            continue
        seen.add(c.doc_id)
        line = f"- Document `{c.doc_id[:8]}...`"
        if c.section_title:
            line += f" — {c.section_title}"
        if c.page_number:
            line += f" (p. {c.page_number})"
        if not c.verified:
            line += " ⚠️ *citation unverified*"
        lines.append(line)
    return "\n".join(lines)


def is_insufficient_context_response(answer_text: str) -> bool:
    """Check if the LLM responded with the INSUFFICIENT_CONTEXT protocol."""
    return answer_text.strip().startswith("INSUFFICIENT_CONTEXT:")
