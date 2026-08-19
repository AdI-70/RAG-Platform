import sys
sys.path.insert(0, "backend")
from dotenv import load_dotenv
load_dotenv("backend/.env")
import os
import asyncio
import json
import os
import time
from pathlib import Path
from typing import List

from app.ingestion.embedder import get_embedder
from app.retrieval.search import QdrantSearcher
from eval.evaluator import GoldenQuestion, compute_retrieval_metrics

STRATEGIES = ["fixed", "structure", "semantic"]
RETRIEVAL_MODES = ["dense", "hybrid"]

async def run_local_benchmark():
    dataset_path = Path("backend/eval/rag_golden.json")
    with open(dataset_path) as f:
        raw = json.load(f)

    questions = [GoldenQuestion(**q) for q in raw["questions"]]
    embedder = get_embedder()
    searcher = QdrantSearcher()

    results = []

    for strategy in STRATEGIES:
        for ret_mode in RETRIEVAL_MODES:
            print(f"\n=================================================================")
            print(f"  Benchmarking: strategy={strategy}  retrieval={ret_mode}")
            print(f"=================================================================")

            latencies = []
            recalls = []
            chunk_recalls = []
            mrrs = []

            for i, q in enumerate(questions, 1):
                try:
                    t0 = time.perf_counter()
                    
                    # 1. Embed query
                    query_embedding = await embedder.embed_query(q.question)
                    
                    # 2. Search
                    collection_override = f"eval_{strategy}"
                    
                    from app.core.config import settings
                    if ret_mode == "dense":
                        settings.rrf_sparse_weight = 0.0
                        settings.rrf_dense_weight = 1.0
                    else:
                        settings.rrf_sparse_weight = 0.4
                        settings.rrf_dense_weight = 0.6
                    
                    candidates = await searcher.search(
                        query_text=q.question,
                        query_embedding=query_embedding,
                        tenant_id="eval",
                        top_k=5,
                        collection_override=collection_override
                    )
                    
                    latencies.append(int((time.perf_counter() - t0) * 1000))
                    
                    retrieved_docs = [c.document_id for c in candidates]
                    retrieved_chunk_ids = [c.chunk_id for c in candidates]

                    recall, chunk_recall, mrr, _ = compute_retrieval_metrics(
                        retrieved_docs, q.source_documents, retrieved_chunk_ids, q.source_chunks
                    )
                    
                    recalls.append(recall)
                    chunk_recalls.append(chunk_recall)
                    mrrs.append(mrr)
                    
                except Exception as e:
                    print(f"Error on question {i}: {e}")

            if recalls:
                avg_recall = sum(recalls) / len(recalls)
                avg_chunk_recall = sum(chunk_recalls) / len(chunk_recalls)
                avg_mrr = sum(mrrs) / len(mrrs)
                avg_lat = sum(latencies) / len(latencies)
            else:
                avg_recall = avg_chunk_recall = avg_mrr = avg_lat = 0.0

            row = {
                "strategy": strategy,
                "retrieval_mode": ret_mode,
                "recall_at_5": avg_recall,
                "chunk_recall_at_5": avg_chunk_recall,
                "mrr": avg_mrr,
                "avg_latency_ms": avg_lat,
                "n_questions": len(questions)
            }
            results.append(row)
            
    print("\n### Benchmark Results")
    print("| Strategy | Mode | Doc Recall@5 | Chunk Recall@5 | MRR | Latency (ms) |")
    print("|----------|------|-------------|----------------|-----|--------------|")
    for r in results:
        print(f"| {r['strategy']:<8} | {r['retrieval_mode']:<4} | {r['recall_at_5']*100:>10.1f}% | {r['chunk_recall_at_5']*100:>13.1f}% | {r['mrr']:.3f} | {r['avg_latency_ms']:>12.1f} |")

if __name__ == "__main__":
    asyncio.run(run_local_benchmark())
