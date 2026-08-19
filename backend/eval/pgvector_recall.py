"""Small labeled-set recall@k runner for the pgvector HNSW index."""

import argparse
import asyncio
import json
from pathlib import Path

from app.ingestion.embedder import get_embedder
from app.retrieval.pgvector import get_pgvector_searcher


async def evaluate(dataset_path: Path, tenant_id: str, roles: list[str], labels: list[str], k: int) -> dict:
    """Dataset records require `query` and `relevant_chunk_ids` fields."""
    records = json.loads(dataset_path.read_text(encoding="utf-8"))
    embedder = get_embedder()
    searcher = get_pgvector_searcher()
    scores = []
    details = []
    for record in records:
        embedding = await embedder.embed_query(record["query"])
        results = await searcher.search(
            query_embedding=embedding, tenant_id=tenant_id, allowed_roles=roles,
            sensitivity_labels=labels, top_k=k,
        )
        returned = {result.chunk_id for result in results}
        expected = set(record["relevant_chunk_ids"])
        recall = len(returned & expected) / len(expected) if expected else 1.0
        scores.append(recall)
        details.append({"query": record["query"], "recall_at_k": recall, "returned_chunk_ids": sorted(returned)})
    return {"k": k, "queries": len(records), "mean_recall_at_k": sum(scores) / len(scores) if scores else 0.0, "details": details}


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure pgvector HNSW recall@k on labeled chunk IDs")
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--roles", nargs="+", default=["viewer"])
    parser.add_argument("--labels", nargs="+", default=["public", "internal"])
    args = parser.parse_args()
    print(json.dumps(asyncio.run(evaluate(args.dataset, args.tenant_id, args.roles, args.labels, args.k)), indent=2))


if __name__ == "__main__":
    main()
