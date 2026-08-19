"""Offline tests for the constrained Phase 1 graph workflow."""

import os
import sys

import pytest
from pydantic import ValidationError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.graph.extractor import estimate_extraction_cost
from app.graph.resolver import normalize_entity_name
from app.graph.schemas import ChunkExtraction


def test_extraction_accepts_declared_relationship_endpoints():
    result = ChunkExtraction.model_validate({
        "source_chunk_id": "chunk-1",
        "entities": [
            {"canonical_name": "FastAPI", "entity_type": "SERVICE"},
            {"canonical_name": "PostgreSQL", "entity_type": "DATABASE"},
        ],
        "relationships": [{
            "source_canonical_name": "FastAPI", "source_type": "SERVICE",
            "target_canonical_name": "PostgreSQL", "target_type": "DATABASE",
            "relationship_type": "CONNECTS_TO", "confidence": 0.96,
            "evidence": "FastAPI connects to PostgreSQL.",
        }],
    })
    assert result.relationships[0].source_canonical_name == "FastAPI"


def test_extraction_rejects_relationship_endpoint_not_declared():
    with pytest.raises(ValidationError, match="endpoint"):
        ChunkExtraction.model_validate({
            "source_chunk_id": "chunk-1",
            "entities": [{"canonical_name": "FastAPI", "entity_type": "SERVICE"}],
            "relationships": [{
                "source_canonical_name": "FastAPI", "source_type": "SERVICE",
                "target_canonical_name": "Redis", "target_type": "DATABASE",
                "relationship_type": "CONNECTS_TO", "confidence": 0.96,
                "evidence": "FastAPI connects to Redis.",
            }],
        })


def test_entity_normalisation_collapses_common_corporate_aliases():
    assert normalize_entity_name("ACME Corporation") == normalize_entity_name("Acme Corp")


def test_cost_estimate_scales_with_document_size():
    small = estimate_extraction_cost([{"text": "short"}])
    large = estimate_extraction_cost([{"text": "long " * 10_000}])
    assert small.estimated_cost_usd > 0
    assert large.estimated_cost_usd > small.estimated_cost_usd
