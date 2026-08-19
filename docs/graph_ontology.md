# Knowledge-graph ontology (Phase 1)

The corpus is the curated FastAPI, Kubernetes, API security, and incident-response runbooks in `corpus/`. It has explicit operational and dependency chains; unrelated content must not be added to this extraction job.

## Entity types

- `SERVICE`, `COMPONENT`, `API_ENDPOINT`, `CONFIGURATION`, `DATABASE`, `TOOL`, `PROCEDURE`

## Relationship types

- `DEPENDS_ON`, `CALLS`, `CONFIGURES`, `CONNECTS_TO`, `USES`, `DEPLOYS`, `MONITORS`, `AUTHENTICATES_WITH`, `MITIGATES`, `TRIGGERS`, `DOCUMENTS`

Extraction accepts only these types. Each relationship is stored with `source_chunk_ids`, `source_version_ids`, the bounded evidence string, and confidence, so graph answers can cite their supporting chunk.

## Retrieval contract

`vector_chunks.chunk_id` is the shared primary key for the pgvector HNSW index, Qdrant payloads, and Neo4j relationship evidence. The pgvector record carries document/version IDs, section path, document date, and the entity IDs mentioned by that chunk. Run `python -m eval.pgvector_recall backend/eval/pgvector_recall_sample.json --tenant-id <tenant UUID>` with a labeled set before relying on routing quality.
