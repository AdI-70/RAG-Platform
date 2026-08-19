# Vector and graph retrieval (Phases 2–3)

## Shared-key contract

Every embedded chunk is written to `vector_chunks` with the same `chunk_id` used by Qdrant and Neo4j relationship evidence. Its metadata includes document ID, version ID, section path, document date, and `entity_ids` mentioned in that chunk.

## pgvector index

The `005_pgvector_chunk_index` migration creates an HNSW cosine index with `m=16` and `ef_construction=64`. Runtime queries set `hnsw.ef_search` from `PGVECTOR_HNSW_EF_SEARCH` (default `80`).

Before enabling the router in production, label a small query set with relevant chunk IDs and measure recall:

```bash
python -m eval.pgvector_recall backend/eval/pgvector_recall_sample.json --tenant-id <tenant UUID> --k 5
```

Tune `PGVECTOR_HNSW_EF_SEARCH` and re-run the benchmark until recall@k is acceptable for the corpus and latency budget.

## Routing and graph security

The router requests a small, JSON-only enum decision: `graph`, `vector`, or `both`. A confidence below `RETRIEVAL_ROUTER_CONFIDENCE_THRESHOLD` runs both paths. Every decision and result count is persisted in `retrieval_route_logs`.

The graph path matches question entities against known aliases, resolves their node IDs, and executes only one of four parameterized templates: `connections`, `paths`, `comparison`, or `aggregation`. A model never writes or executes Cypher. Graph relationships yield cited chunk IDs, which are then fetched from pgvector with tenant, role, and sensitivity filters before any text is returned.
