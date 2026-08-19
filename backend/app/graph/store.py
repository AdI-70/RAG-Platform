"""Neo4j writes designed to be idempotent and citation preserving."""

import hashlib
from contextlib import contextmanager
from typing import Iterator

from app.core.config import settings
from app.graph.ontology import ENTITY_TYPES, RELATIONSHIP_TYPES
from app.graph.resolver import ResolvedEntity


class Neo4jGraphStore:
    def __init__(self) -> None:
        self._driver = None

    def _get_driver(self):
        if self._driver is None:
            from neo4j import GraphDatabase

            self._driver = GraphDatabase.driver(settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password))
        return self._driver

    @contextmanager
    def session(self) -> Iterator:
        session = self._get_driver().session(database=settings.neo4j_database)
        try:
            yield session
        finally:
            session.close()

    def ensure_schema(self) -> None:
        with self.session() as session:
            session.run("CREATE CONSTRAINT entity_identity IF NOT EXISTS FOR (e:Entity) REQUIRE (e.tenant_id, e.entity_type, e.canonical_name) IS UNIQUE")

    def candidates(self, tenant_id: str, entity_type: str) -> list[dict]:
        with self.session() as session:
            return [record.data() for record in session.run(
                "MATCH (e:Entity {tenant_id: $tenant_id, entity_type: $entity_type}) RETURN e.canonical_name AS canonical_name, e.aliases AS aliases, e.embedding AS embedding",
                tenant_id=tenant_id,
                entity_type=entity_type,
            )]

    @staticmethod
    def entity_id(tenant_id: str, entity_type: str, canonical_name: str) -> str:
        return hashlib.sha256(f"{tenant_id}:{entity_type}:{canonical_name.casefold()}".encode()).hexdigest()

    def upsert_entity(self, tenant_id: str, entity: ResolvedEntity) -> str:
        if entity.entity_type not in ENTITY_TYPES:
            raise ValueError(f"Unsupported entity type: {entity.entity_type}")
        entity_id = self.entity_id(tenant_id, entity.entity_type, entity.canonical_name)
        label = entity.entity_type.title().replace("_", "")
        query = f"""
        MERGE (e:Entity:{label} {{tenant_id: $tenant_id, entity_type: $entity_type, canonical_name: $canonical_name}})
        ON CREATE SET e.id = $id, e.aliases = $aliases, e.embedding = $embedding, e.created_at = datetime()
        ON MATCH SET e.aliases = reduce(items = coalesce(e.aliases, []), item IN $aliases | CASE WHEN item IN items THEN items ELSE items + item END), e.updated_at = datetime()
        RETURN e.id AS id
        """
        with self.session() as session:
            record = session.run(query, tenant_id=tenant_id, entity_type=entity.entity_type, canonical_name=entity.canonical_name, id=entity_id, aliases=entity.aliases, embedding=entity.embedding).single()
            return record["id"]

    def upsert_relationship(self, source_id: str, target_id: str, relationship_type: str, *, source_chunk_id: str, source_document_id: str, source_version_id: str, confidence: float, evidence: str) -> None:
        if relationship_type not in RELATIONSHIP_TYPES:
            raise ValueError(f"Unsupported relationship type: {relationship_type}")
        query = f"""
        MATCH (source:Entity {{id: $source_id}}), (target:Entity {{id: $target_id}})
        MERGE (source)-[r:{relationship_type}]->(target)
        ON CREATE SET r.source_chunk_ids = [$source_chunk_id], r.source_document_ids = [$source_document_id], r.source_version_ids = [$source_version_id], r.evidence = [$evidence], r.confidences = [$confidence], r.created_at = datetime()
        ON MATCH SET r.source_chunk_ids = CASE WHEN $source_chunk_id IN r.source_chunk_ids THEN r.source_chunk_ids ELSE r.source_chunk_ids + $source_chunk_id END,
                     r.source_document_ids = CASE WHEN $source_document_id IN r.source_document_ids THEN r.source_document_ids ELSE r.source_document_ids + $source_document_id END,
                     r.source_version_ids = CASE WHEN $source_version_id IN r.source_version_ids THEN r.source_version_ids ELSE r.source_version_ids + $source_version_id END,
                     r.evidence = CASE WHEN $evidence IN r.evidence THEN r.evidence ELSE r.evidence + $evidence END,
                     r.confidences = CASE WHEN $confidence IN r.confidences THEN r.confidences ELSE r.confidences + $confidence END,
                     r.updated_at = datetime()
        """
        with self.session() as session:
            session.run(query, source_id=source_id, target_id=target_id, source_chunk_id=source_chunk_id, source_document_id=source_document_id, source_version_id=source_version_id, confidence=confidence, evidence=evidence).consume()

    def find_question_entities(self, tenant_id: str, question: str) -> list[str]:
        """Extract question entities from known aliases without generating database code."""
        query = """
            MATCH (e:Entity {tenant_id: $tenant_id})
            WHERE any(alias IN coalesce(e.aliases, [e.canonical_name])
                      WHERE toLower($question) CONTAINS toLower(alias))
            RETURN DISTINCT e.id AS id
            LIMIT 12
        """
        with self.session() as session:
            return [record["id"] for record in session.run(query, tenant_id=tenant_id, question=question)]

    def query_evidence(self, tenant_id: str, entity_ids: list[str], query_type: str, limit: int) -> list[dict]:
        """Run a fixed Cypher template and return citation-backed readable facts."""
        templates = {
            "connections": """
                MATCH (entity:Entity {tenant_id: $tenant_id})-[r]-(other:Entity {tenant_id: $tenant_id})
                WHERE entity.id IN $entity_ids
                RETURN entity.canonical_name AS source_name, type(r) AS relationship_type,
                       other.canonical_name AS target_name, r.source_chunk_ids AS source_chunk_ids
                LIMIT $limit
            """,
            "paths": """
                MATCH p=(start:Entity {tenant_id: $tenant_id})-[*1..3]-(finish:Entity {tenant_id: $tenant_id})
                WHERE start.id IN $entity_ids AND finish.id IN $entity_ids AND start.id < finish.id
                UNWIND relationships(p) AS r
                RETURN startNode(r).canonical_name AS source_name, type(r) AS relationship_type,
                       endNode(r).canonical_name AS target_name, r.source_chunk_ids AS source_chunk_ids
                LIMIT $limit
            """,
            "comparison": """
                MATCH (entity:Entity {tenant_id: $tenant_id})-[r]-(other:Entity {tenant_id: $tenant_id})
                WHERE entity.id IN $entity_ids
                RETURN entity.canonical_name AS source_name, type(r) AS relationship_type,
                       other.canonical_name AS target_name, r.source_chunk_ids AS source_chunk_ids
                LIMIT $limit
            """,
            "aggregation": """
                MATCH (entity:Entity {tenant_id: $tenant_id})-[r]-(other:Entity {tenant_id: $tenant_id})
                WHERE entity.id IN $entity_ids
                RETURN entity.canonical_name AS source_name, type(r) AS relationship_type,
                       other.canonical_name AS target_name, r.source_chunk_ids AS source_chunk_ids
                LIMIT $limit
            """,
        }
        if query_type not in templates:
            raise ValueError(f"Unsupported graph query template: {query_type}")
        with self.session() as session:
            records = session.run(templates[query_type], tenant_id=tenant_id, entity_ids=entity_ids, limit=limit)
            return [record.data() for record in records]

    def close(self) -> None:
        if self._driver is not None:
            self._driver.close()
