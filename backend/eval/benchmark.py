"""
RAG Benchmark — Chunking Strategy & Retrieval Mode Comparison
=============================================================
Runs the golden evaluation dataset against every combination of:
  - Chunking strategy: fixed | structure | semantic
  - Retrieval mode:    dense-only | hybrid (BM25 + RRF)

Produces a comparison table like:

  Strategy     Mode      Recall@5  C-Recall@5   MRR    Correctness  Faithfulness  Citations
  ──────────────────────────────────────────────────────────────────────────────────────────
  fixed        dense      XX.X%      XX.X%    0.XXX     XX.X%        XX.X%        XX.X%
  fixed        hybrid     XX.X%      XX.X%    0.XXX     XX.X%        XX.X%        XX.X%
  structure    dense      XX.X%      XX.X%    0.XXX     XX.X%        XX.X%        XX.X%
  structure    hybrid     XX.X%      XX.X%    0.XXX     XX.X%        XX.X%        XX.X%
  semantic     dense      XX.X%      XX.X%    0.XXX     XX.X%        XX.X%        XX.X%
  semantic     hybrid     XX.X%      XX.X%    0.XXX     XX.X%        XX.X%        XX.X%

Usage:
    cd backend
    python eval/benchmark.py --base-url http://localhost:8000 --api-key <token>
    python eval/benchmark.py --base-url http://localhost:8000 --api-key <token> --mode retrieval
    python eval/benchmark.py ... --strategies fixed structure  # subset only
"""

import argparse
import json
import os
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import List, Optional

import requests

# ── Import evaluator functions directly ──────────────────────────────────────
import sys
sys.path.insert(0, str(Path(__file__).parent))
from evaluator import (
    GoldenQuestion,
    EvalResult,
    compute_retrieval_metrics,
    judge_answer_correctness,
    judge_faithfulness,
    judge_citation_accuracy,
)

STRATEGIES = ["fixed", "structure", "semantic"]
RETRIEVAL_MODES = ["dense", "hybrid"]


@dataclass
class BenchmarkRow:
    strategy: str
    retrieval_mode: str
    recall_at_5: float = 0.0
    chunk_recall_at_5: float = 0.0
    mrr: float = 0.0
    answer_correctness: float = 0.0
    faithfulness: float = 0.0
    citation_accuracy: float = 0.0
    abstention_rate: float = 0.0
    avg_latency_ms: float = 0.0
    n_questions: int = 0
    errors: int = 0


def call_rag_pipeline(
    base_url: str,
    api_key: str,
    question: str,
    strategy: str,
    retrieval_mode: str,
    collection_override: str,
    tenant_id: str = "eval",
) -> dict:
    """
    Call the RAG platform with explicit chunking strategy and retrieval mode overrides.
    The API must support these as query parameters (or we test with separate deployments).
    Falls back to the API's default if params are not supported.
    """
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "query": question,
        "tenant_id": tenant_id,
        "top_k": 5,
        "include_debug": True,
        # Extension params — only used if the API exposes them
        "chunking_strategy": strategy,
        "retrieval_mode": retrieval_mode,
        "collection_override": collection_override,
    }
    resp = requests.post(
        f"{base_url}/api/v1/query",
        headers=headers,
        json=payload,
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()


def run_benchmark(
    dataset_path: str,
    base_url: str,
    api_key: str,
    mode: str = "retrieval",
    strategies: Optional[List[str]] = None,
    retrieval_modes: Optional[List[str]] = None,
    collection_prefix: str = "eval",
    max_questions: Optional[int] = None,
    output_path: Optional[str] = None,
) -> List[BenchmarkRow]:
    with open(dataset_path) as f:
        raw = json.load(f)

    questions = [GoldenQuestion(**q) for q in raw["questions"]]
    if max_questions:
        questions = questions[:max_questions]

    strategies = strategies or STRATEGIES
    retrieval_modes = retrieval_modes or RETRIEVAL_MODES

    rows: List[BenchmarkRow] = []

    for strategy in strategies:
        for ret_mode in retrieval_modes:
            print(f"\n{'='*64}")
            print(f"  Benchmarking: strategy={strategy}  retrieval={ret_mode}")
            print(f"{'='*64}")

            row = BenchmarkRow(
                strategy=strategy,
                retrieval_mode=ret_mode,
                n_questions=len(questions),
            )

            recalls, chunk_recalls, mrrs = [], [], []
            correctnesses, faithfulnesses, citations = [], [], []
            latencies = []
            abstentions = 0
            errors = 0

            for i, q in enumerate(questions, 1):
                print(f"  [{i:02d}/{len(questions)}] {q.id}: {q.question[:60]}...")
                try:
                    t0 = time.perf_counter()
                    collection_override = f"{collection_prefix}_{strategy}"
                    resp = call_rag_pipeline(base_url, api_key, q.question, strategy, ret_mode, collection_override)
                    latencies.append(int((time.perf_counter() - t0) * 1000))

                    answer = resp.get("answer", "")
                    sources = resp.get("sources", [])
                    retrieved_docs = [s.get("document_id", s.get("source", "")) for s in sources]
                    context_texts = [s.get("text", "") for s in sources]
                    retrieved_chunk_ids = [s.get("chunk_id", "") for s in sources]

                    recall, chunk_recall, mrr, _ = compute_retrieval_metrics(
                        retrieved_docs, q.source_documents, retrieved_chunk_ids, q.source_chunks
                    )
                    recalls.append(recall)
                    chunk_recalls.append(chunk_recall)
                    mrrs.append(mrr)

                    if answer.startswith("INSUFFICIENT_CONTEXT"):
                        abstentions += 1

                    if mode == "full":
                        correctnesses.append(judge_answer_correctness(q.question, q.expected_answer, answer))
                        faithfulnesses.append(judge_faithfulness(answer, context_texts))
                        citations.append(judge_citation_accuracy(answer, context_texts))
                        time.sleep(0.4)  # rate-limit Gemini judge

                except Exception as e:
                    errors += 1
                    print(f"     ⚠️  {e}")

            # Aggregate
            n = max(len(recalls), 1)
            row.recall_at_5 = sum(recalls) / n
            row.chunk_recall_at_5 = sum(chunk_recalls) / n
            row.mrr = sum(mrrs) / n
            row.abstention_rate = abstentions / len(questions)
            row.avg_latency_ms = sum(latencies) / max(len(latencies), 1)
            row.errors = errors

            if mode == "full" and correctnesses:
                row.answer_correctness = sum(correctnesses) / len(correctnesses)
                row.faithfulness = sum(faithfulnesses) / len(faithfulnesses)
                row.citation_accuracy = sum(citations) / len(citations)

            rows.append(row)
            print(f"  ✓  Recall@5={row.recall_at_5*100:.1f}%  C-Recall@5={row.chunk_recall_at_5*100:.1f}%  MRR={row.mrr:.3f}  Latency={row.avg_latency_ms:.0f}ms")

    # ── Print comparison table ───────────────────────────────────────────────
    _print_table(rows, mode)

    # ── Save results ─────────────────────────────────────────────────────────
    if output_path is None:
        output_path = str(Path(dataset_path).parent / "benchmark_results_latest.json")
    with open(output_path, "w") as f:
        json.dump([asdict(r) for r in rows], f, indent=2)
    print(f"\n  Results saved to: {output_path}\n")

    return rows


def _print_table(rows: List[BenchmarkRow], mode: str):
    full = mode == "full"
    header = f"  {'Strategy':<12} {'Mode':<8} {'Recall@5':>9} {'C-Recall@5':>10} {'MRR':>7}"
    if full:
        header += f" {'Correct':>9} {'Faith':>8} {'Cite':>8}"
    header += f" {'Abstain':>8} {'Latency':>9}"

    print(f"\n{'='*75}")
    print("  Benchmark Comparison Table")
    print(f"{'='*75}")
    print(header)
    print("  " + "─" * 73)

    for r in rows:
        line = f"  {r.strategy:<12} {r.retrieval_mode:<8} {r.recall_at_5*100:>8.1f}% {r.chunk_recall_at_5*100:>9.1f}% {r.mrr:>7.3f}"
        if full:
            line += f" {r.answer_correctness*100:>8.1f}% {r.faithfulness*100:>7.1f}% {r.citation_accuracy*100:>7.1f}%"
        line += f" {r.abstention_rate*100:>7.1f}% {r.avg_latency_ms:>7.0f}ms"
        print(line)

    print(f"{'='*75}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="RAG Benchmark — Chunking & Retrieval Comparison")
    parser.add_argument("--dataset", default="eval/rag_golden.json")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--api-key", default="")
    parser.add_argument("--mode", choices=["retrieval", "full"], default="retrieval",
                        help="'retrieval' measures Recall/MRR only; 'full' adds LLM-judge metrics")
    parser.add_argument("--strategies", nargs="+", choices=STRATEGIES, default=STRATEGIES)
    parser.add_argument("--retrieval-modes", nargs="+", choices=RETRIEVAL_MODES, default=RETRIEVAL_MODES)
    parser.add_argument("--collection-prefix", default="eval", help="Prefix for isolated Qdrant collections")
    parser.add_argument("--max-questions", type=int, default=None)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    run_benchmark(
        dataset_path=args.dataset,
        base_url=args.base_url,
        api_key=args.api_key,
        mode=args.mode,
        strategies=args.strategies,
        retrieval_modes=args.retrieval_modes,
        collection_prefix=args.collection_prefix,
        max_questions=args.max_questions,
        output_path=args.output,
    )
