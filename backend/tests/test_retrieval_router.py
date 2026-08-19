"""Offline tests for route safety and shared-key path merging."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.retrieval.pipeline import _merge_paths
from app.retrieval.router import GraphQueryType, RetrievalRoute, RetrievalRouter
from app.retrieval.search import RetrievalCandidate


def candidate(chunk_id: str, source: str, score: float) -> RetrievalCandidate:
    return RetrievalCandidate(chunk_id=chunk_id, document_id="doc", version_id="version", tenant_id="tenant", text="text", section_title="", page_number=None, score=score, source=source)


def test_heuristic_routes_connection_question_to_low_confidence_fallback():
    decision = RetrievalRouter._heuristic("What depends on Redis?")
    assert decision.route == RetrievalRoute.GRAPH
    assert decision.low_confidence_fallback
    assert decision.graph_query_type == GraphQueryType.CONNECTIONS


def test_heuristic_routes_definition_to_vector_fallback():
    decision = RetrievalRouter._heuristic("What is the data retention policy?")
    assert decision.route == RetrievalRoute.VECTOR
    assert decision.low_confidence_fallback


def test_shared_chunk_id_merges_graph_and_vector_paths():
    results = _merge_paths([candidate("same", "graph", 0.3)], [candidate("same", "pgvector", 0.8), candidate("other", "pgvector", 0.6)])
    by_id = {item.chunk_id: item for item in results}
    assert set(by_id) == {"same", "other"}
    assert by_id["same"].source == "graph"
    assert by_id["same"].score == 1.0
