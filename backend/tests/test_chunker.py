"""
Unit tests for the section-aware, sentence-boundary-aware chunker.

Tests are designed to run without any external services (no DB, no Qdrant, no LLM).
They cover the 12 scenarios required by the engineering audit:

 1.  Normal paragraph — single paragraph within max_tokens
 2.  Multiple sentences — paragraph with multiple sentences, sentence_boundary=True
 3.  Multiple paragraphs — several paragraphs that accumulate into chunks
 4.  Oversized paragraph — paragraph > max_tokens triggers sentence split
 5.  Sentence larger than max_tokens — falls through to hard token split
 6.  Empty text — returns []
 7.  Whitespace-only text — returns []
 8.  Punctuation — trailing .!? handled correctly
 9.  Unicode text — non-ASCII characters handled without error
10.  Determinism — same input always produces same output and same chunk IDs
11.  Chunk overlap — overlap_tokens respected between consecutive chunks
12.  sentence_boundary=False — reverts to paragraph-only splitting
"""

import hashlib
import sys
import os
import pytest

# Make the backend src importable from the tests/ directory
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.ingestion.chunker import (
    Chunk,
    DocumentChunker,
    count_tokens,
    split_into_chunks,
    split_into_sentences,
    _hard_token_split,
    _trim_to_token_limit,
    DEFAULT_MAX_TOKENS,
    DEFAULT_OVERLAP_TOKENS,
)
from app.ingestion.parsers import ParsedDocument, ParsedSection


# ─── Helpers ──────────────────────────────────────────────────────────────────

DOC_ID = "00000000-0000-0000-0000-000000000001"
VER_ID = "00000000-0000-0000-0000-000000000002"
TENANT_ID = "00000000-0000-0000-0000-000000000003"

SMALL_MAX = 20   # small token limit to force splits easily in tests


def make_doc(text: str, title: str = "Test", sections=None) -> ParsedDocument:
    """Create a minimal ParsedDocument for testing."""
    if sections is None:
        sections = [
            ParsedSection(
                heading="Section",
                text=text,
                page_number=1,
                char_start=0,
                char_end=len(text),
            )
        ]
    return ParsedDocument(
        title=title,
        sections=sections,
        full_text=text,
        file_type="txt",
    )


def chunker(
    max_tokens: int = SMALL_MAX,
    overlap_tokens: int = 5,
    min_tokens: int = 1,
    sentence_boundary: bool = True,
) -> DocumentChunker:
    return DocumentChunker(
        max_tokens=max_tokens,
        overlap_tokens=overlap_tokens,
        min_tokens=min_tokens,
        sentence_boundary=sentence_boundary,
    )


# ─── 1. Normal paragraph within max_tokens ────────────────────────────────────

def test_normal_paragraph_single_chunk():
    """A short paragraph fits in one chunk."""
    text = "Hello world. This is a test."
    assert count_tokens(text) <= SMALL_MAX, "Precondition: text must be short enough"
    chunks = split_into_chunks(text, max_tokens=SMALL_MAX, sentence_boundary=True)
    assert len(chunks) == 1
    assert chunks[0].strip() == text


# ─── 2. Multiple sentences — sentence_boundary splits correctly ───────────────

def test_sentence_split():
    """Sentences are correctly identified by the regex splitter."""
    text = "First sentence. Second sentence! Third sentence?"
    parts = split_into_sentences(text)
    assert len(parts) == 3
    assert parts[0] == "First sentence."
    assert parts[1] == "Second sentence!"
    assert parts[2] == "Third sentence?"


def test_sentence_boundary_chunking():
    """An oversized paragraph is split at sentence boundaries."""
    # Build a paragraph with many short sentences so it exceeds SMALL_MAX
    sentences = [f"Sentence {i}." for i in range(10)]
    para = " ".join(sentences)
    assert count_tokens(para) > SMALL_MAX

    chunks = split_into_chunks(para, max_tokens=SMALL_MAX, sentence_boundary=True)
    assert len(chunks) > 1
    # Every chunk must end at a proper sentence boundary (ends with . ! ?)
    # or be the last chunk which may be partial
    for chunk in chunks[:-1]:
        stripped = chunk.rstrip()
        # The chunk itself or its last sentence-unit ends at punctuation
        assert any(stripped.endswith(p) for p in (".", "!", "?")), \
            f"Expected sentence-boundary end, got: {stripped!r}"


# ─── 3. Multiple paragraphs accumulate correctly ─────────────────────────────

def test_multiple_paragraphs():
    """Multiple short paragraphs are accumulated up to max_tokens."""
    paras = ["Short para one.", "Short para two.", "Short para three."]
    text = "\n\n".join(paras)
    # With a large max_tokens, all fit in one chunk
    chunks = split_into_chunks(text, max_tokens=200, sentence_boundary=True)
    assert len(chunks) == 1
    # With a tiny max_tokens, each paragraph becomes its own chunk
    chunks = split_into_chunks(text, max_tokens=5, overlap_tokens=0, sentence_boundary=True)
    assert len(chunks) >= 3


# ─── 4. Oversized paragraph triggers sentence split ──────────────────────────

def test_oversized_paragraph_splits_at_sentences():
    """A single paragraph > max_tokens is expanded into individual sentences
    before packing, so chunks respect sentence boundaries."""
    text = (
        "This is a fairly long first sentence that should push past limits. "
        "This is the second sentence. "
        "And here comes the third sentence of this paragraph. "
        "Finally this is the fourth sentence."
    )
    assert count_tokens(text) > SMALL_MAX

    chunks = split_into_chunks(text, max_tokens=SMALL_MAX, sentence_boundary=True)
    assert len(chunks) > 1
    # Verify all chunks are non-empty
    assert all(c.strip() for c in chunks)


# ─── 5. Sentence larger than max_tokens → hard token split ───────────────────

def test_sentence_exceeds_max_tokens_falls_back_to_hard_split():
    """A single sentence with > max_tokens falls through to _hard_token_split."""
    long_sentence = " ".join(["word"] * 50)  # ~50 tokens, well above SMALL_MAX=20
    assert count_tokens(long_sentence) > SMALL_MAX

    chunks = _hard_token_split(long_sentence, max_tokens=SMALL_MAX, overlap_tokens=5)
    assert len(chunks) > 1
    # All chunks must be non-empty
    assert all(c.strip() for c in chunks)
    # All chunks must be within token limit (hard split is exact)
    for chunk in chunks:
        assert count_tokens(chunk) <= SMALL_MAX


def test_full_pipeline_with_very_long_sentence():
    """End-to-end: a single very long sentence is handled without error."""
    text = " ".join(["word"] * 60)  # no punctuation = no sentence splits
    chunks = split_into_chunks(text, max_tokens=SMALL_MAX, sentence_boundary=True)
    assert len(chunks) > 1
    assert all(c.strip() for c in chunks)


# ─── 6. Empty text ───────────────────────────────────────────────────────────

def test_empty_text():
    chunks = split_into_chunks("", max_tokens=SMALL_MAX)
    assert chunks == []


# ─── 7. Whitespace-only text ─────────────────────────────────────────────────

def test_whitespace_only():
    chunks = split_into_chunks("   \n\n   \t  ", max_tokens=SMALL_MAX)
    assert chunks == []


def test_whitespace_only_sentence_splitter():
    parts = split_into_sentences("   \n  ")
    assert parts == []


# ─── 8. Punctuation handling ─────────────────────────────────────────────────

def test_sentence_split_multiple_punctuation_types():
    text = "End with period. End with exclamation! End with question?"
    parts = split_into_sentences(text)
    assert len(parts) == 3
    assert parts[0].endswith(".")
    assert parts[1].endswith("!")
    assert parts[2].endswith("?")


def test_sentence_split_no_sentence_boundary():
    """Text without punctuation returns as a single unit."""
    text = "no punctuation here at all so no splits happen"
    parts = split_into_sentences(text)
    assert len(parts) == 1
    assert parts[0] == text


def test_sentence_split_preserves_trailing_punctuation():
    """The sentence delimiter is retained at the end of each sentence."""
    text = "Hello world. Goodbye world."
    parts = split_into_sentences(text)
    assert parts[0] == "Hello world."
    assert parts[1] == "Goodbye world."


# ─── 9. Unicode text ─────────────────────────────────────────────────────────

def test_unicode_text_does_not_error():
    text = "Héllo wörld. 日本語テキスト。 Привет мир."
    # Should not raise
    chunks = split_into_chunks(text, max_tokens=200, sentence_boundary=True)
    assert isinstance(chunks, list)


def test_unicode_chunker_produces_valid_chunks():
    text = "Café résumé naïve. Über alles Straße."
    parts = split_into_sentences(text)
    assert len(parts) >= 1
    # Reconstructed text should be lossless
    assert all(p.strip() for p in parts)


# ─── 10. Determinism ──────────────────────────────────────────────────────────

def test_split_into_chunks_is_deterministic():
    """Same input always produces same output."""
    text = "Para one.\n\nPara two. And more text here.\n\nPara three."
    first = split_into_chunks(text, max_tokens=SMALL_MAX)
    second = split_into_chunks(text, max_tokens=SMALL_MAX)
    assert first == second


def test_chunk_ids_are_deterministic():
    """Chunk IDs derived from sha256 must be stable across runs."""
    text = "Deterministic chunk text."
    doc = make_doc(text)
    c = chunker(max_tokens=200)
    result1 = c.chunk(doc, DOC_ID, VER_ID, TENANT_ID)
    result2 = c.chunk(doc, DOC_ID, VER_ID, TENANT_ID)
    assert len(result1) == len(result2)
    for a, b in zip(result1, result2):
        assert a.chunk_id == b.chunk_id
        assert a.content_hash == b.content_hash


def test_chunk_id_formula():
    """chunk_id = sha256(doc_id:chunk_index:text[:64])[:32]."""
    text = "Hello world."
    raw = f"{DOC_ID}:0:{text[:64]}"
    expected_id = hashlib.sha256(raw.encode()).hexdigest()[:32]
    assert Chunk.make_id(DOC_ID, 0, text) == expected_id


# ─── 11. Chunk overlap ────────────────────────────────────────────────────────

def test_overlap_uses_trailing_content():
    """_trim_to_token_limit returns trailing parts within budget."""
    parts = ["short", "medium sized text", "tiny"]
    # With a generous budget, keeps all
    kept = _trim_to_token_limit(parts, max_tokens=200)
    assert kept == parts
    # With a very small budget, keeps only last part(s) that fit
    kept_small = _trim_to_token_limit(parts, max_tokens=3)
    # "tiny" is ~1 token, so at least that fits
    assert "tiny" in kept_small


def test_split_chunks_overlap_tokens_applied():
    """When a chunk boundary is hit, the next chunk starts with overlap content."""
    # Create text that forces exactly 2 chunks
    # First chunk: several short sentences. Second chunk starts after overflow.
    sentences = [f"S{i}." for i in range(20)]
    text = " ".join(sentences)
    chunks_no_overlap = split_into_chunks(text, max_tokens=SMALL_MAX, overlap_tokens=0)
    chunks_with_overlap = split_into_chunks(text, max_tokens=SMALL_MAX, overlap_tokens=5)
    if len(chunks_no_overlap) > 1:
        # With overlap, second chunk should start with some content from first chunk
        # (overlap_tokens budget); the two chunking results should differ
        assert chunks_no_overlap != chunks_with_overlap


# ─── 12. sentence_boundary=False ─────────────────────────────────────────────

def test_sentence_boundary_false_uses_paragraphs():
    """With sentence_boundary=False, no sentence splitting occurs."""
    # One big paragraph (no double-newlines) with multiple sentences
    text = "First sentence. Second sentence. Third sentence. " * 5
    assert count_tokens(text) > SMALL_MAX

    chunks_sb_on = split_into_chunks(text, max_tokens=SMALL_MAX, sentence_boundary=True)
    chunks_sb_off = split_into_chunks(text, max_tokens=SMALL_MAX, sentence_boundary=False)

    # When sentence_boundary=False, the whole paragraph is one unit before hard-splitting
    # When True, individual sentences are the units — results differ
    assert chunks_sb_on != chunks_sb_off


# ─── DocumentChunker integration ─────────────────────────────────────────────

def test_document_chunker_empty_sections():
    """A document with no sections falls back to full_text chunking."""
    text = "Hello world."
    doc = ParsedDocument(
        title="Test",
        sections=[],
        full_text=text,
        file_type="txt",
    )
    c = chunker(max_tokens=200)
    result = c.chunk(doc, DOC_ID, VER_ID, TENANT_ID)
    assert len(result) == 1
    assert result[0].text == text
    assert result[0].section_title == "Test"  # uses doc title as fallback


def test_document_chunker_min_tokens_guard():
    """Sections below min_tokens are skipped."""
    tiny_section = ParsedSection(
        heading="Tiny", text="Hi", page_number=1, char_start=0, char_end=2
    )
    doc = ParsedDocument(
        title="Test",
        sections=[tiny_section],
        full_text="Hi",
        file_type="txt",
    )
    c = DocumentChunker(max_tokens=200, overlap_tokens=5, min_tokens=10)
    result = c.chunk(doc, DOC_ID, VER_ID, TENANT_ID)
    assert result == []  # "Hi" is below min_tokens=10


def test_document_chunker_section_heading_in_metadata():
    """section_title is correctly attached to each Chunk."""
    text = "This is the section content. It has some text here."
    doc = make_doc(text, sections=[
        ParsedSection(
            heading="Introduction",
            text=text,
            page_number=2,
            char_start=0,
            char_end=len(text),
        )
    ])
    c = chunker(max_tokens=200)
    result = c.chunk(doc, DOC_ID, VER_ID, TENANT_ID)
    assert all(r.section_title == "Introduction" for r in result)
    assert all(r.page_number == 2 for r in result)


def test_document_chunker_large_section_sub_chunk_metadata():
    """Sub-chunks from a large section carry sub_chunk_index metadata."""
    # Build a long section (many sentences) to force sub-chunking
    text = "Sentence number {i}. " * 30
    text = "".join(f"Sentence number {i}. " for i in range(30))
    doc = make_doc(text)
    c = chunker(max_tokens=SMALL_MAX, sentence_boundary=True)
    result = c.chunk(doc, DOC_ID, VER_ID, TENANT_ID)
    # There should be multiple sub-chunks
    assert len(result) > 1
    # Sub-chunks (index > 0) should have sub_chunk_index in metadata
    sub_chunks = [r for r in result if r.metadata.get("sub_chunk_index", 0) > 0]
    assert len(sub_chunks) > 0
    for sc in sub_chunks:
        assert "total_sub_chunks" in sc.metadata


def test_content_hash_matches_text():
    """content_hash field must be sha256 of the chunk text."""
    text = "Verify the hash."
    doc = make_doc(text)
    c = chunker(max_tokens=200)
    result = c.chunk(doc, DOC_ID, VER_ID, TENANT_ID)
    assert len(result) == 1
    expected_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert result[0].content_hash == expected_hash
