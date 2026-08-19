import sys
sys.path.insert(0, "backend")
from dotenv import load_dotenv
load_dotenv("backend/.env")

import asyncio
import json
import time
from pathlib import Path

from app.ingestion.embedder import get_embedder
from app.retrieval.search import QdrantSearcher
from app.retrieval.pipeline import RetrievalResult
from app.generation.pipeline import GenerationPipeline, GenerationRequest

THRESHOLDS = [0.05, 0.1, 0.15, 0.20, 0.25, 0.30]

async def run_calibration():
    dataset_path = Path("backend/eval/rag_golden.json")
    with open(dataset_path, encoding='utf-8') as f:
        raw = json.load(f)

    questions = raw["questions"]
    print(f"\nSweeping thresholds {THRESHOLDS} across {len(questions)} questions...")
    
    # Store results: {threshold: {"true_abstain": 0, "false_abstain": 0, "true_answer": 0, "false_answer": 0}}
    results = {t: {"true_abstain": 0, "false_abstain": 0, "true_answer": 0, "false_answer": 0} for t in THRESHOLDS}
    
    total_should_abstain = sum(1 for q in questions if q.get("type") in ["no_answer", "ambiguous"])
    embedder = get_embedder()
    searcher = QdrantSearcher()
    from app.retrieval.reranker import get_cross_encoder_reranker
    reranker = get_cross_encoder_reranker()
    pipeline = GenerationPipeline()
    
    for i, q in enumerate(questions, 1):
        print(f"[{i}/{len(questions)}] Processing: {q['question'][:50]}...")
        
        # 1. Retrieval
        try:
            query_embedding = await embedder.embed_query(q["question"])
            candidates = await searcher.search(
                query_text=q["question"],
                query_embedding=query_embedding,
                tenant_id="eval",
                top_k=15,
                collection_override="eval_fixed"
            )
            
            # Rerank
            reranked = await reranker.rerank(
                query=q["question"],
                candidates=candidates,
                top_k=5,
            )
            
            ret_result = RetrievalResult(query=q["question"], chunks=reranked)
            
            should_abstain = q.get("type") in ["no_answer", "ambiguous"]
            
            for t in THRESHOLDS:
                did_abstain = False
                if not ret_result.chunks:
                    did_abstain = True
                else:
                    import math
                    raw_score = ret_result.chunks[0].score
                    top_score = 1.0 / (1.0 + math.exp(-raw_score))
                    if top_score < t:
                        did_abstain = True
                
                if should_abstain:
                    if did_abstain:
                        results[t]["true_abstain"] += 1
                    else:
                        results[t]["false_answer"] += 1
                else:
                    if did_abstain:
                        results[t]["false_abstain"] += 1
                    else:
                        results[t]["true_answer"] += 1
        except Exception as e:
            print(f"Error on question {i}: {e}")
            
    print("\n### Calibration Results")
    print("| Threshold | True Abstain | False Abstain | True Answer | False Answer | Abstention F1 |")
    print("|-----------|--------------|---------------|-------------|--------------|---------------|")
    
    for t in THRESHOLDS:
        r = results[t]
        
        # F1 Score for Abstention (Class = "Abstain")
        tp = r["true_abstain"]
        fp = r["false_abstain"]
        fn = r["false_answer"] # Should have abstained, but answered
        
        precision = tp / (tp + fp) if (tp + fp) > 0 else 0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0
        f1 = 2 * (precision * recall) / (precision + recall) if (precision + recall) > 0 else 0
        
        print(f"| {t:.2f}      | {tp:12} | {fp:13} | {r['true_answer']:11} | {fn:12} | {f1:.3f}         |")
        
if __name__ == "__main__":
    asyncio.run(run_calibration())
