"""
Section-aware document chunker with stable chunk IDs.

Strategy:
- Split on section boundaries first (headings from parser)
- If a section is too large (> max_tokens), split recursively on paragraphs
- Use token-based limits with configurable overlap
- Stable chunk IDs based on content hash (for idempotent re-ingestion)
- Minimum chunk size guard (skip near-empty chunks)
"""

import hashlib
import re
from dataclasses import dataclass, field
from typing import List, Optional
from uuid import UUID

import tiktoken

from app.ingestion.parsers import ParsedDocument, ParsedSection
from app.core.logging import get_logger

logger = get_logger(__name__)

# Tokenizer — using cl100k_base (GPT-4 compatible, good approximation for Gemini)
_TOKENIZER = tiktoken.get_encoding("cl100k_base")

DEFAULT_MAX_TOKENS = 512
DEFAULT_OVERLAP_TOKENS = 64
DEFAULT_MIN_TOKENS = 20


@dataclass
class Chunk:
    """A single chunk ready for embedding and storage."""

    chunk_id: str  # stable ID = sha256(doc_id + chunk_index + text[:64])
    document_id: str
    version_id: str
    tenant_id: str
    chunk_index: int
    text: str
    section_title: Optional[str]
    page_number: Optional[int]
    char_start: int
    char_end: int
    token_count: int
    content_hash: str  # sha256 of full text
    metadata: dict = field(default_factory=dict)

    @classmethod
    def make_id(cls, document_id: str, chunk_index: int, text: str) -> str:
        raw = f"{document_id}:{chunk_index}:{text[:64]}"
        return hashlib.sha256(raw.encode()).hexdigest()[:32]


def count_tokens(text: str) -> int:
    """Count tokens in text using the cl100k_base tokenizer."""
    return len(_TOKENIZER.encode(text, disallowed_special=()))


def split_into_chunks(
    text: str,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
) -> List[str]:
    """
    Split text into overlapping token-limited chunks.
    Uses paragraph boundaries first, then falls back to token-based splitting.
    """
    paragraphs = [p.strip() for p in re.split(r"\n\n+", text) if p.strip()]

    chunks: List[str] = []
    current_parts: List[str] = []
    current_tokens = 0

    for para in paragraphs:
        para_tokens = count_tokens(para)

        if para_tokens > max_tokens:
            # Paragraph itself is too long — split on sentences
            sentences = re.split(r"(?<=[.!?])\s+", para)
            for sent in sentences:
                sent_tokens = count_tokens(sent)
                if current_tokens + sent_tokens > max_tokens and current_parts:
                    chunks.append("\n\n".join(current_parts))
                    # Overlap: keep last N tokens worth of sentences
                    overlap_parts = _trim_to_token_limit(current_parts, overlap_tokens)
                    current_parts = overlap_parts
                    current_tokens = sum(count_tokens(p) for p in current_parts)
                current_parts.append(sent)
                current_tokens += sent_tokens
        elif current_tokens + para_tokens > max_tokens and current_parts:
            chunks.append("\n\n".join(current_parts))
            # Overlap: keep last overlap_tokens worth of content
            overlap_parts = _trim_to_token_limit(current_parts, overlap_tokens)
            current_parts = overlap_parts + [para]
            current_tokens = sum(count_tokens(p) for p in current_parts)
        else:
            current_parts.append(para)
            current_tokens += para_tokens

    if current_parts:
        chunks.append("\n\n".join(current_parts))

    return [c for c in chunks if c.strip()]


def _trim_to_token_limit(parts: List[str], max_tokens: int) -> List[str]:
    """Return the trailing parts that fit within max_tokens (for overlap)."""
    result = []
    total = 0
    for part in reversed(parts):
        t = count_tokens(part)
        if total + t > max_tokens:
            break
        result.insert(0, part)
        total += t
    return result


class DocumentChunker:
    """
    Produces stable, metadata-rich chunks from a ParsedDocument.
    """

    def __init__(
        self,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
        min_tokens: int = DEFAULT_MIN_TOKENS,
    ):
        self.max_tokens = max_tokens
        self.overlap_tokens = overlap_tokens
        self.min_tokens = min_tokens

    def chunk(
        self,
        parsed_doc: ParsedDocument,
        document_id: str,
        version_id: str,
        tenant_id: str,
    ) -> List[Chunk]:
        """
        Convert a ParsedDocument into a list of Chunks.
        - Respects section boundaries
        - Splits oversized sections into sub-chunks
        - Attaches heading, page, and offset metadata
        - Assigns stable chunk IDs
        """
        chunks: List[Chunk] = []
        chunk_index = 0

        if not parsed_doc.sections:
            # Fallback: chunk full text
            sub_chunks = split_into_chunks(
                parsed_doc.full_text, self.max_tokens, self.overlap_tokens
            )
            for text in sub_chunks:
                c = self._make_chunk(
                    text=text,
                    document_id=document_id,
                    version_id=version_id,
                    tenant_id=tenant_id,
                    chunk_index=chunk_index,
                    section_title=parsed_doc.title,
                    page_number=None,
                    char_start=0,
                    char_end=len(text),
                )
                chunks.append(c)
                chunk_index += 1
            return chunks

        for section in parsed_doc.sections:
            token_count = count_tokens(section.text)

            if token_count < self.min_tokens:
                logger.debug(
                    "Skipping near-empty section",
                    tokens=token_count,
                    heading=section.heading,
                )
                continue

            if token_count <= self.max_tokens:
                # Section fits in one chunk
                c = self._make_chunk(
                    text=section.text,
                    document_id=document_id,
                    version_id=version_id,
                    tenant_id=tenant_id,
                    chunk_index=chunk_index,
                    section_title=section.heading,
                    page_number=section.page_number,
                    char_start=section.char_start,
                    char_end=section.char_end,
                )
                chunks.append(c)
                chunk_index += 1
            else:
                # Section too large — split into sub-chunks, each tagged with heading
                sub_chunks = split_into_chunks(
                    section.text, self.max_tokens, self.overlap_tokens
                )
                heading_prefix = (
                    f"**Section: {section.heading}**\n\n" if section.heading else ""
                )

                for i, sub_text in enumerate(sub_chunks):
                    # Prepend section heading to each sub-chunk for retrieval context
                    full_text = (
                        heading_prefix + sub_text
                        if i > 0 and heading_prefix
                        else sub_text
                    )
                    c = self._make_chunk(
                        text=full_text,
                        document_id=document_id,
                        version_id=version_id,
                        tenant_id=tenant_id,
                        chunk_index=chunk_index,
                        section_title=section.heading,
                        page_number=section.page_number,
                        char_start=section.char_start,
                        char_end=section.char_end,
                        metadata={
                            "sub_chunk_index": i,
                            "total_sub_chunks": len(sub_chunks),
                        },
                    )
                    chunks.append(c)
                    chunk_index += 1

        logger.info(
            "Chunking complete",
            document_id=document_id,
            sections=len(parsed_doc.sections),
            chunks=len(chunks),
        )
        return chunks

    def _make_chunk(
        self,
        text: str,
        document_id: str,
        version_id: str,
        tenant_id: str,
        chunk_index: int,
        section_title: Optional[str],
        page_number: Optional[int],
        char_start: int,
        char_end: int,
        metadata: Optional[dict] = None,
    ) -> Chunk:
        content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        chunk_id = Chunk.make_id(document_id, chunk_index, text)
        token_count = count_tokens(text)

        return Chunk(
            chunk_id=chunk_id,
            document_id=document_id,
            version_id=version_id,
            tenant_id=tenant_id,
            chunk_index=chunk_index,
            text=text,
            section_title=section_title,
            page_number=page_number,
            char_start=char_start,
            char_end=char_end,
            token_count=token_count,
            content_hash=content_hash,
            metadata=metadata or {},
        )


# Module-level default chunker instance
default_chunker = DocumentChunker(
    max_tokens=DEFAULT_MAX_TOKENS,
    overlap_tokens=DEFAULT_OVERLAP_TOKENS,
    min_tokens=DEFAULT_MIN_TOKENS,
)
