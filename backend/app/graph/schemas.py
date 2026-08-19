"""Strict, provider-independent models for graph extraction results."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.graph.ontology import ENTITY_TYPES, RELATIONSHIP_TYPES


class ExtractedEntity(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    canonical_name: str = Field(min_length=1, max_length=256)
    entity_type: Literal[*ENTITY_TYPES]


class ExtractedRelationship(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_canonical_name: str = Field(min_length=1, max_length=256)
    source_type: Literal[*ENTITY_TYPES]
    target_canonical_name: str = Field(min_length=1, max_length=256)
    target_type: Literal[*ENTITY_TYPES]
    relationship_type: Literal[*RELATIONSHIP_TYPES]
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: str = Field(min_length=1, max_length=600)


class ChunkExtraction(BaseModel):
    """A valid extraction response for exactly one known source chunk."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_chunk_id: str = Field(min_length=1, max_length=128)
    entities: list[ExtractedEntity] = Field(default_factory=list, max_length=30)
    relationships: list[ExtractedRelationship] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def relationship_entities_are_declared(self) -> "ChunkExtraction":
        declared = {(entity.canonical_name.casefold(), entity.entity_type) for entity in self.entities}
        for relation in self.relationships:
            source = (relation.source_canonical_name.casefold(), relation.source_type)
            target = (relation.target_canonical_name.casefold(), relation.target_type)
            if source not in declared or target not in declared:
                raise ValueError("Each relationship endpoint must appear in entities")
        return self
