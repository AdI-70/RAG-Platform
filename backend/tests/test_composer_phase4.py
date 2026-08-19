"""Offline tests for the Phase 4 grounded merger.

The composer is the only place that converts a mix of graph facts and retrieved
passages into a citation-backed answer. These tests exercise the five Phase 4
requirements without spinning up Neo4j, Qdrant, Postgres, or any LLM:

1. Graph paths are rendered to readable statements (no raw triples in the prompt).
2. Duplicates across graph and passages are dropped before the prompt is built.
3. The prompt labels graph-derived facts and retrieved passages as separate blocks.
4. Citations are required and validated against the retrieved chunk set.
5. Invalid answers are rejected and the LLM is asked to regenerate, bounded.
6. If all regenerations fail validation, the composer returns a refusal envelope.
"""

from __future__ import annotations

import asyncio
import os
import sys
from dataclasses import dataclass
from typing import List

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.agents.composer import (  # noqa: E402
    AnswerComposerAgent,
    collect_graph_facts,
)
from app.generation.citations import (  # noqa: E402
    Citation,
    extract_and_verify_citations,
    is_insufficient_context_response,
)
from app.generation.prompt_builder import build_prompt  # noqa: E402
from app.retrieval.search import RetrievalCandidate  # noqa: E402


# ── Fixtures ────────────────────────────────────────────────────────────────


def make_chunk(
    chunk_id: str,
    document_id: str = "doc-1",
    text: str = "FastAPI is a Python web framework.",
    section_title: str = "Overview",
    graph_facts: list[str] | None = None,
) -> RetrievalCandidate:
    """Build a RetrievalCandidate with optional rendered graph facts."""
    metadata: dict = {}
    if graph_facts is not None:
        metadata["graph_facts"] = graph_facts
    return RetrievalCandidate(
        chunk_id=chunk_id,
        document_id=document_id,
        version_id="v1",
        tenant_id="t1",
        text=text,
        section_title=section_title,
        page_number=None,
        score=0.9,
        source="vector",
        metadata=metadata,
        role_tags=["viewer"],
    )


# ── 1. Graph paths render to readable prose ────────────────────────────────


def test_collect_graph_facts_dedupes_across_chunks():
    """The same traversal appearing on two chunks must only land in context once."""
    chunk_a = make_chunk("c1", graph_facts=["FastAPI depends on Pydantic."])
    chunk_b = make_chunk("c2", graph_facts=["FastAPI depends on Pydantic.", "Pydantic validates data."])
    chunk_c = make_chunk("c3")  # no graph facts

    facts = collect_graph_facts([chunk_a, chunk_b, chunk_c])
    rendered = [f for f, _ in facts]
    assert rendered == ["FastAPI depends on Pydantic.", "Pydantic validates data."]


# ── 2. Prompt labels graph-derived facts and passages as separate blocks ──


def test_prompt_separates_graph_facts_from_passages_with_labels():
    chunk = make_chunk(
        "c1",
        text="FastAPI supports OAuth2 with JWT.",
        graph_facts=["FastAPI authenticates with OAuth2."],
    )
    messages = build_prompt("How does FastAPI handle auth?", [chunk])
    assert len(messages) == 2
    user_msg = messages[1]["content"]

    assert "Graph-derived facts" in user_msg
    assert "Retrieved passages" in user_msg
    # Graph fact is rendered into prose, not a raw triple.
    assert "FastAPI authenticates with OAuth2." in user_msg
    # Passage is still present and labeled with chunk id for citation.
    assert "FastAPI supports OAuth2 with JWT." in user_msg
    assert "chunk_id=c1" in user_msg


# ── 3. Citation extraction flags unverified chunk ids ─────────────────────


def test_citation_verifier_rejects_invented_chunk_ids():
    chunk = make_chunk("c1", text="FastAPI is a web framework.")
    # Citation must be co-located with the claim sentence, per the prompt contract.
    text = "FastAPI is a web framework [Source: doc_id=doc-1, chunk_id=c1]."
    result = extract_and_verify_citations(text, [chunk])
    assert result.is_grounded is True
    assert result.all_verified is True
    assert result.unverified_citations == []


def test_citation_verifier_flags_invented_chunks():
    chunk = make_chunk("c1", text="FastAPI is a web framework.")
    text = "FastAPI is a web framework [Source: doc_id=doc-1, chunk_id=ghost]."
    result = extract_and_verify_citations(text, [chunk])
    assert result.is_grounded is False
    assert result.all_verified is False
    assert "doc_id=doc-1,chunk=ghost" in result.unverified_citations


def test_citation_verifier_flags_uncited_claims():
    chunk = make_chunk("c1", text="FastAPI is a web framework.")
    # First sentence is cited; second is an unsourced claim.
    text = "FastAPI is a web framework [Source: doc_id=doc-1, chunk_id=c1].\nIt was released in 2018."
    result = extract_and_verify_citations(text, [chunk])
    assert any("released" in claim for claim in result.uncited_claims)


def test_citation_after_sentence_punctuation_still_covers_the_claim():
    chunk = make_chunk("c1", text="FastAPI is a web framework.")
    text = "FastAPI is a web framework. [Source: doc_id=doc-1, chunk_id=c1]"
    result = extract_and_verify_citations(text, [chunk])
    assert result.is_grounded is True
    assert result.uncited_claims == []


# ── 4. Composer rejects & regenerates on first failure ────────────────────


@dataclass
class _ScriptedLLM:
    """Tiny deterministic LLM stand-in that returns the next canned response."""

    responses: List[str]
    calls: int = 0

    async def generate(self, messages, temperature=0.0, use_pro=False, model_provider="auto"):
        from app.generation.llm_client import GenerationResult

        text = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        return GenerationResult(
            text=text,
            model="scripted",
            provider="scripted",
            prompt_tokens=10,
            completion_tokens=20,
            cost_usd=0.0,
        )


def test_composer_rejects_and_regenerates_then_returns_valid_answer():
    """First answer cites a chunk that was never retrieved; second cites the real one."""
    chunk = make_chunk("c1", text="FastAPI is a web framework.")
    responses = [
        # Attempt 1: cites a chunk that does not exist in retrieved set
        '{"answer": "FastAPI is a web framework [Source: doc_id=doc-1, chunk_id=ghost]."}',
        # Attempt 2: cites the actual retrieved chunk
        '{"answer": "FastAPI is a web framework [Source: doc_id=doc-1, chunk_id=c1]."}',
    ]
    llm = _ScriptedLLM(responses)
    agent = AnswerComposerAgent(llm)  # type: ignore[arg-type]

    # Force a two-attempt budget for this test: initial response plus one repair.
    from app.core import config as config_module

    original = config_module.settings.citation_regeneration_attempts
    config_module.settings.citation_regeneration_attempts = 2
    try:
        composed = asyncio.run(
            agent.compose("What is FastAPI?", [chunk])
        )
    finally:
        config_module.settings.citation_regeneration_attempts = original

    assert llm.calls == 2, "composer should regenerate once on first failure"
    assert composed.is_refusal is False
    assert composed.regeneration_attempts == 2
    assert composed.is_grounded is True
    assert composed.unverified_citations == []
    assert composed.uncited_claims == []


def test_composer_returns_refusal_when_regeneration_budget_exhausted():
    """If the LLM keeps inventing citations, composer must refuse rather than ship them."""
    chunk = make_chunk("c1", text="FastAPI is a web framework.")
    responses = [
        # First attempt: invalid citation
        '{"answer": "FastAPI is a web framework [Source: doc_id=doc-1, chunk_id=ghost]."}',
        # Second attempt: still invalid
        '{"answer": "FastAPI is a web framework [Source: doc_id=doc-1, chunk_id=phantom]."}',
    ]
    llm = _ScriptedLLM(responses)
    agent = AnswerComposerAgent(llm)  # type: ignore[arg-type]

    from app.core import config as config_module

    original = config_module.settings.citation_regeneration_attempts
    config_module.settings.citation_regeneration_attempts = 2
    try:
        composed = asyncio.run(
            agent.compose("What is FastAPI?", [chunk])
        )
    finally:
        config_module.settings.citation_regeneration_attempts = original

    assert composed.is_refusal is True
    assert is_insufficient_context_response(composed.answer_text) is True
    assert composed.citations == []


def test_composer_passes_through_insufficient_context_from_llm():
    """The LLM can also refuse; composer must surface that as a refusal without regenerating."""
    chunk = make_chunk("c1", text="FastAPI is a web framework.")
    responses = [
        "INSUFFICIENT_CONTEXT: The corpus does not describe the deployment topology.",
    ]
    llm = _ScriptedLLM(responses)
    agent = AnswerComposerAgent(llm)  # type: ignore[arg-type]

    composed = asyncio.run(
        agent.compose("What is the deployment topology?", [chunk])
    )

    assert composed.is_refusal is True
    assert llm.calls == 1, "no regeneration should fire on a clean refusal"
    assert is_insufficient_context_response(composed.answer_text) is True


def test_composer_treats_unparseable_llm_output_as_refusal():
    """A model that returns prose instead of strict JSON must not bypass citations."""
    chunk = make_chunk("c1", text="FastAPI is a web framework.")
    responses = [
        "FastAPI is a web framework.",  # not JSON, no citation
    ]
    llm = _ScriptedLLM(responses)
    agent = AnswerComposerAgent(llm)  # type: ignore[arg-type]

    composed = asyncio.run(
        agent.compose("What is FastAPI?", [chunk])
    )

    assert composed.is_refusal is True
    assert "INSUFFICIENT_CONTEXT" in composed.answer_text
    assert composed.regeneration_attempts == 1
