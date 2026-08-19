"""
RAG Evaluation Engine — Phase D
===============================
Measures five key RAG quality metrics against the golden dataset:

  Retrieval metrics:
  1. Recall@5             — fraction of source docs appearing in top-5
  2. MRR                  — reciprocal rank of first relevant result

  Generation/Grounding metrics:
  3. Answer Correctness   — does the generated answer match the expected answer?
  4. Faithfulness         — are generated claims grounded in retrieved context?
  5. Citation Accuracy    — do cited sources actually support the claims?

Uses Gemini as the LLM-as-judge for the three generative metrics and completeness.
Can be run offline (retrieval only) or fully online.

Usage:
    cd backend
    python eval/evaluator.py --dataset eval/rag_golden.json --base-url http://localhost:8000 --api-key <your_key>
    python eval/evaluator.py --dataset eval/rag_golden.json --base-url http://localhost:8000 --api-key <your_key> --mode retrieval
"""

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import List, Dict, Optional, Any, Tuple

import requests

# ─── Gemini judge setup ───────────────────────────────────────────────────────
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "AIzaSyBupm4fLxmwMnXmt_ha6IETvNXGjHxCf8s")
GEMINI_JUDGE_MODEL = "gemini-1.5-flash"
GEMINI_API_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_JUDGE_MODEL}:generateContent"

# ─── Data models ─────────────────────────────────────────────────────────────
@dataclass
class GoldenQuestion:
    id: str
    question: str
    expected_answer: str
    source_documents: List[str]
    type: str
    difficulty: str
    source_chunks: List[str] = field(default_factory=list)


@dataclass
class EvalResult:
    question_id: str
    question: str
    question_type: str
    difficulty: str
    expected_answer: str
    generated_answer: str = ""
    retrieved_doc_ids: List[str] = field(default_factory=list)
    retrieval_hit: bool = False           # At least one source doc retrieved
    recall_at_5: float = 0.0             # Fraction of source docs in top-5
    chunk_recall_at_5: float = 0.0       # Fraction of source chunks in top-5 (if available, else proxy)
    mrr: float = 0.0                      # Reciprocal rank of first hit
    answer_correctness: Optional[float] = None   # 0.0–1.0
    faithfulness: Optional[float] = None          # 0.0–1.0
    citation_accuracy: Optional[float] = None     # 0.0–1.0
    abstained: bool = False
    error: str = ""
    latency_ms: int = 0


@dataclass
class AggregateMetrics:
    total_questions: int = 0
    retrieval_recall_at_5: float = 0.0
    retrieval_chunk_recall_at_5: float = 0.0
    retrieval_mrr: float = 0.0
    retrieval_hit_rate: float = 0.0
    answer_correctness: float = 0.0
    faithfulness: float = 0.0
    citation_accuracy: float = 0.0
    abstention_rate: float = 0.0
    avg_latency_ms: float = 0.0
    # Per type
    by_type: Dict[str, Any] = field(default_factory=dict)
    # Per difficulty
    by_difficulty: Dict[str, Any] = field(default_factory=dict)


# ─── Gemini judge calls ───────────────────────────────────────────────────────
def _call_gemini(prompt: str) -> str:
    """Call the Gemini API with a prompt and return the text response."""
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.0, "maxOutputTokens": 512}
    }
    resp = requests.post(
        GEMINI_API_URL,
        params={"key": GEMINI_API_KEY},
        json=payload,
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    return data["candidates"][0]["content"]["parts"][0]["text"].strip()


def judge_answer_correctness(question: str, expected: str, generated: str) -> float:
    """
    LLM-as-judge: is the generated answer correct relative to the expected answer?
    Returns a score from 0.0 to 1.0.
    """
    # No-answer questions: check if the system correctly abstained
    if expected.startswith("INSUFFICIENT_CONTEXT"):
        if "INSUFFICIENT_CONTEXT" in generated or "don't know" in generated.lower() or "cannot answer" in generated.lower():
            return 1.0
        else:
            return 0.0

    prompt = f"""You are evaluating a RAG system's answer correctness.

Question: {question}
Expected Answer: {expected}
Generated Answer: {generated}

Rate how correct the generated answer is compared to the expected answer.
Score 1.0 if the answer is fully correct and complete.
Score 0.5 if partially correct.
Score 0.0 if incorrect or contradicts the expected answer.

Respond with ONLY a number between 0.0 and 1.0. No explanation."""

    try:
        result = _call_gemini(prompt)
        return min(1.0, max(0.0, float(result)))
    except Exception:
        return 0.0


def judge_completeness(question: str, expected: str, generated: str) -> float:
    """
    LLM-as-judge: does the generated answer completely address all requirements of the question?
    Returns a score from 0.0 to 1.0.
    """
    if expected.startswith("INSUFFICIENT_CONTEXT"):
        return 1.0 if "INSUFFICIENT_CONTEXT" in generated else 0.0

    prompt = f"""You are evaluating a RAG system's answer completeness.

Question: {question}
Expected components based on expected answer: {expected}
Generated Answer: {generated}

Evaluate whether the generated answer covers all key requirements, components, and details asked in the question.
Score 1.0 if all components are fully addressed.
Score 0.5 if some components are addressed but others are missing.
Score 0.0 if the core requirement is completely unaddressed.

Respond with ONLY a number between 0.0 and 1.0. No explanation."""

    try:
        result = _call_gemini(prompt)
        return min(1.0, max(0.0, float(result)))
    except Exception:
        return 0.0


def judge_faithfulness(generated_answer: str, context_chunks: List[str]) -> float:
    """
    LLM-as-judge: are the claims in the generated answer grounded in the retrieved context?
    Returns a score from 0.0 to 1.0.
    """
    if not context_chunks or not generated_answer:
        return 0.0

    context = "\n---\n".join(context_chunks[:5])  # Top 5 chunks only
    prompt = f"""You are evaluating whether a generated answer is grounded in the provided context.

Retrieved Context:
{context}

Generated Answer:
{generated_answer}

Rate the faithfulness of the generated answer — the extent to which all claims in the answer
are directly supported by the retrieved context above (no hallucinations).

Score 1.0 if all claims are directly supported by the context.
Score 0.5 if some claims are supported but others are not clearly found in the context.
Score 0.0 if the answer contains significant claims not supported by the context.

Respond with ONLY a number between 0.0 and 1.0. No explanation."""

    try:
        result = _call_gemini(prompt)
        return min(1.0, max(0.0, float(result)))
    except Exception:
        return 0.0


def judge_citation_accuracy(generated_answer: str, context_chunks: List[str]) -> float:
    """
    LLM-as-judge: do the citations in the generated answer actually match the cited sources?
    Returns a score from 0.0 to 1.0.
    """
    if not context_chunks or not generated_answer:
        return 0.0

    # If no citations present, treat as uncited (neutral — not a failure)
    if "[Source:" not in generated_answer:
        return 0.5  # No citations to verify

    context = "\n---\n".join(context_chunks[:5])
    prompt = f"""You are verifying citation accuracy in a RAG system's response.

Retrieved Context:
{context}

Generated Answer (with citations):
{generated_answer}

Evaluate whether the citations in the answer ([Source: ...] tags) refer to sources that actually
contain the information being cited. Do the citations support the specific claim they are attached to?

Score 1.0 if all citations are accurate and support their respective claims.
Score 0.5 if some citations are accurate but others are weak or imprecise.
Score 0.0 if citations do not match the cited content or are hallucinated.

Respond with ONLY a number between 0.0 and 1.0. No explanation."""

    try:
        result = _call_gemini(prompt)
        return min(1.0, max(0.0, float(result)))
    except Exception:
        return 0.0


# ─── Retrieval metric computation ─────────────────────────────────────────────
def compute_retrieval_metrics(
    retrieved_docs: List[str], source_docs: List[str], retrieved_chunks: List[str] = None, source_chunks: List[str] = None, k: int = 5
) -> Tuple[float, float, float, bool]:
    """
    Compute Recall@K, Chunk Recall@K, and MRR for a single question.
    
    Args:
        retrieved_docs: Ordered list of retrieved document IDs/names (most relevant first)
        source_docs: Ground-truth source document names
        retrieved_chunks: Ordered list of retrieved chunk IDs
        source_chunks: Ground-truth source chunk IDs
        k: Cutoff rank

    Returns:
        (recall_at_k, chunk_recall_at_k, mrr, hit)
    """
    if not source_docs:
        return 1.0, 1.0, 1.0, True  # No-answer questions: pass retrieval automatically

    retrieved_k = retrieved_docs[:k]

    # Normalize names for fuzzy matching (just basename)
    def norm(s: str) -> str:
        return Path(s).stem.lower()

    source_norms = {norm(d) for d in source_docs}
    retrieved_norms = [norm(d) for d in retrieved_k]

    # Recall@K
    unique_retrieved = set(retrieved_norms)
    hits = sum(1 for d in unique_retrieved if d in source_norms)
    recall = hits / len(source_norms)

    # MRR: first rank where a source doc appears
    mrr = 0.0
    for rank, doc in enumerate(retrieved_norms, start=1):
        if doc in source_norms:
            mrr = 1.0 / rank
            break

    hit = hits > 0

    # Chunk Recall@K
    chunk_recall = 0.0
    if source_chunks:
        # Exact chunk-level matching
        retrieved_c = (retrieved_chunks or [])[:k]
        unique_chunks = set(retrieved_c)
        chunk_hits = sum(1 for c in unique_chunks if c in source_chunks)
        chunk_recall = chunk_hits / len(source_chunks)
    else:
        # Proxy method: doc-level matching as a proxy for chunk relevance if no ground truth chunks
        chunk_recall = recall

    return recall, chunk_recall, mrr, hit


# ─── RAG pipeline call ────────────────────────────────────────────────────────
def call_rag_pipeline(base_url: str, api_key: str, question: str, tenant_id: str = "eval") -> Dict:
    """
    Call the RAG platform query endpoint and return the full response dict.
    """
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "query": question,
        "tenant_id": tenant_id,
        "top_k": 5,
        "debug": True,
    }
    resp = requests.post(
        f"{base_url}/api/v1/query",
        headers=headers,
        json=payload,
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()


# ─── Main evaluator ───────────────────────────────────────────────────────────
def run_evaluation(
    dataset_path: str,
    base_url: str,
    api_key: str,
    mode: str = "full",  # "retrieval" | "full"
    output_path: Optional[str] = None,
    max_questions: Optional[int] = None,
) -> AggregateMetrics:
    """
    Run the full evaluation suite against the RAG platform.
    
    Args:
        dataset_path: Path to rag_golden.json
        base_url: Base URL of the running RAG API (e.g. http://localhost:8000)
        api_key: API Bearer token for the RAG platform
        mode: 'retrieval' for Recall/MRR only, 'full' for all 4 metrics
        output_path: Optional path to write per-question results JSON
        max_questions: Optional cap for quick smoke tests
    """
    with open(dataset_path) as f:
        raw = json.load(f)

    questions = [GoldenQuestion(**q) for q in raw["questions"]]
    if max_questions:
        questions = questions[:max_questions]

    results: List[EvalResult] = []

    print(f"\n{'='*60}")
    print(f"  RAG Evaluation Suite — {len(questions)} questions ({mode} mode)")
    print(f"{'='*60}\n")

    for i, q in enumerate(questions, start=1):
        print(f"[{i:02d}/{len(questions)}] {q.id} ({q.type}/{q.difficulty}): {q.question[:70]}...")
        result = EvalResult(
            question_id=q.id,
            question=q.question,
            question_type=q.type,
            difficulty=q.difficulty,
            expected_answer=q.expected_answer,
        )

        try:
            t0 = time.perf_counter()
            resp = call_rag_pipeline(base_url, api_key, q.question)
            result.latency_ms = int((time.perf_counter() - t0) * 1000)

            # Extract answer and retrieved docs
            result.generated_answer = resp.get("answer", "")
            result.abstained = resp.get("answer", "").startswith("INSUFFICIENT_CONTEXT")

            sources = resp.get("sources", [])
            if not sources and resp.get("debug_info"):
                # Handle debug_info extraction if sources are not top-level
                sources = resp.get("debug_info", {}).get("sources", [])
                
            result.retrieved_doc_ids = [s.get("document_id", s.get("source", "")) for s in sources]
            retrieved_chunk_ids = [s.get("chunk_id", "") for s in sources]
            context_texts = [s.get("text", "") for s in sources]

            # Metric 1: Retrieval
            recall, chunk_recall, mrr, hit = compute_retrieval_metrics(
                result.retrieved_doc_ids, q.source_documents, retrieved_chunk_ids, q.source_chunks
            )
            result.recall_at_5 = recall
            result.chunk_recall_at_5 = chunk_recall
            result.mrr = mrr
            result.retrieval_hit = hit

            if mode == "full":
                # Metric 2: Answer Correctness
                result.answer_correctness = judge_answer_correctness(
                    q.question, q.expected_answer, result.generated_answer
                )
                # Metric 3: Faithfulness
                result.faithfulness = judge_faithfulness(result.generated_answer, context_texts)
                # Metric 4: Citation Accuracy
                result.citation_accuracy = judge_citation_accuracy(result.generated_answer, context_texts)

        except Exception as e:
            result.error = str(e)
            print(f"     ⚠️  ERROR: {e}")

        results.append(result)
        # Brief summary per question
        status = "✓" if result.retrieval_hit else "✗"
        print(f"     {status}  Recall@5={result.recall_at_5:.2f}  MRR={result.mrr:.2f}", end="")
        if mode == "full" and result.answer_correctness is not None:
            print(f"  Correctness={result.answer_correctness:.2f}  Faith={result.faithfulness:.2f}", end="")
        print()

        # Rate-limit Gemini judge calls
        if mode == "full":
            time.sleep(0.5)

    # ─── Aggregate ────────────────────────────────────────────────
    agg = _aggregate(results, mode)

    # ─── Print report ─────────────────────────────────────────────
    _print_report(agg, results)

    # ─── Write results ────────────────────────────────────────────
    if output_path is None:
        output_path = str(Path(dataset_path).parent / "eval_results_latest.json")

    with open(output_path, "w") as f:
        json.dump({
            "metrics": asdict(agg),
            "results": [asdict(r) for r in results],
        }, f, indent=2)
    print(f"\n  Results saved to: {output_path}")

    return agg


def _aggregate(results: List[EvalResult], mode: str) -> AggregateMetrics:
    total = len(results)
    if total == 0:
        return AggregateMetrics()

    successful = [r for r in results if not r.error]
    if not successful:
        return AggregateMetrics(total_questions=total)

    agg = AggregateMetrics(total_questions=total)
    agg.retrieval_recall_at_5 = sum(r.recall_at_5 for r in successful) / len(successful)
    agg.retrieval_chunk_recall_at_5 = sum(r.chunk_recall_at_5 for r in successful) / len(successful)
    agg.retrieval_mrr = sum(r.mrr for r in successful) / len(successful)
    agg.retrieval_hit_rate = sum(1 for r in successful if r.retrieval_hit) / len(successful)
    agg.abstention_rate = sum(1 for r in successful if r.abstained) / len(successful)
    agg.avg_latency_ms = sum(r.latency_ms for r in successful) / len(successful)

    if mode == "full":
        scored = [r for r in successful if r.answer_correctness is not None]
        if scored:
            agg.answer_correctness = sum(r.answer_correctness for r in scored) / len(scored)
            agg.faithfulness = sum(r.faithfulness for r in scored) / len(scored)
            agg.citation_accuracy = sum(r.citation_accuracy for r in scored) / len(scored)

    # Per type
    for qtype in {"lookup", "multi_hop", "no_answer", "ambiguous", "technical", "cross_document"}:
        group = [r for r in successful if r.question_type == qtype]
        if group:
            agg.by_type[qtype] = {
                "count": len(group),
                "recall_at_5": sum(r.recall_at_5 for r in group) / len(group),
                "chunk_recall_at_5": sum(r.chunk_recall_at_5 for r in group) / len(group),
                "mrr": sum(r.mrr for r in group) / len(group),
            }
            if mode == "full":
                scored = [r for r in group if r.answer_correctness is not None]
                if scored:
                    agg.by_type[qtype]["answer_correctness"] = sum(r.answer_correctness for r in scored) / len(scored)

    # Per difficulty
    for diff in {"easy", "medium", "hard"}:
        group = [r for r in successful if r.difficulty == diff]
        if group:
            agg.by_difficulty[diff] = {
                "count": len(group),
                "recall_at_5": sum(r.recall_at_5 for r in group) / len(group),
                "chunk_recall_at_5": sum(r.chunk_recall_at_5 for r in group) / len(group),
            }

    return agg


def _print_report(agg: AggregateMetrics, results: List[EvalResult]):
    print(f"\n{'='*60}")
    print(f"  RAG Evaluation Report")
    print(f"{'='*60}")
    print(f"  Total questions  : {agg.total_questions}")
    print(f"\n  ── Retrieval ──────────────────────────────────────────")
    print(f"  Recall@5         : {agg.retrieval_recall_at_5*100:.1f}%")
    print(f"  Chunk Recall@5   : {agg.retrieval_chunk_recall_at_5*100:.1f}%")
    print(f"  MRR              : {agg.retrieval_mrr:.3f}")
    print(f"  Hit Rate         : {agg.retrieval_hit_rate*100:.1f}%")
    print(f"\n  ── Generation ─────────────────────────────────────────")
    if agg.answer_correctness > 0:
        print(f"  Answer Correctness: {agg.answer_correctness*100:.1f}%")
        print(f"  Faithfulness      : {agg.faithfulness*100:.1f}%")
        print(f"  Citation Accuracy : {agg.citation_accuracy*100:.1f}%")
    else:
        print(f"  (Run with --mode full to compute generation metrics)")
    print(f"\n  ── Behaviour ──────────────────────────────────────────")
    print(f"  Abstention Rate  : {agg.abstention_rate*100:.1f}%")
    print(f"  Avg Latency      : {agg.avg_latency_ms:.0f} ms")

    if agg.by_type:
        print(f"\n  ── By Question Type ────────────────────────────────")
        for qtype, stats in agg.by_type.items():
            corr = f"  Correctness={stats.get('answer_correctness', 0)*100:.0f}%" if 'answer_correctness' in stats else ""
            print(f"  {qtype:<16} n={stats['count']:02d}  Recall={stats['recall_at_5']*100:.0f}%{corr}")

    if agg.by_difficulty:
        print(f"\n  ── By Difficulty ───────────────────────────────────")
        for diff, stats in agg.by_difficulty.items():
            print(f"  {diff:<8} n={stats['count']:02d}  Recall={stats['recall_at_5']*100:.0f}%")

    errors = [r for r in results if r.error]
    if errors:
        print(f"\n  ── Errors ({len(errors)}) ─────────────────────────────────")
        for r in errors:
            print(f"  {r.question_id}: {r.error[:80]}")

    print(f"\n{'='*60}\n")


# ─── CLI entry point ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="RAG Evaluation Engine")
    parser.add_argument("--dataset", default="eval/rag_golden.json", help="Path to golden dataset JSON")
    parser.add_argument("--base-url", default="http://localhost:8000", help="RAG API base URL")
    parser.add_argument("--api-key", default="", help="Bearer token for RAG API")
    parser.add_argument("--mode", choices=["retrieval", "full"], default="retrieval",
                        help="'retrieval' for Recall/MRR only, 'full' for all 4 metrics (calls Gemini judge)")
    parser.add_argument("--output", default=None, help="Path to write JSON results (default: eval/eval_results_latest.json)")
    parser.add_argument("--max-questions", type=int, default=None, help="Limit number of questions (for quick testing)")
    args = parser.parse_args()

    run_evaluation(
        dataset_path=args.dataset,
        base_url=args.base_url,
        api_key=args.api_key,
        mode=args.mode,
        output_path=args.output,
        max_questions=args.max_questions,
    )
