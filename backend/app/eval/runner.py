"""
Evaluation runner and metrics computation.
Runs the gold eval dataset against the live RAG pipeline and gates CI.
"""

import asyncio
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional
from uuid import uuid4

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


# ── Quality gate thresholds (must match implementation_plan.md) ───────────────
QUALITY_GATES = {
    "retrieval_recall_at_5": 0.85,
    "citation_precision": 0.90,
    "grounded_answer_rate": 0.95,
    "hallucination_rate": 0.03,  # lower is better
    "refusal_correctness": 0.98,
    "p95_latency_ms": 4000.0,
}


@dataclass
class EvalQuestion:
    id: str
    category: str
    question: str
    expected_doc_keywords: List[str]
    expected_answer_traits: List[str]
    expected_refusal: bool
    min_allowed_roles: List[str]
    difficulty: str
    multi_hop: bool
    notes: str = ""


@dataclass
class EvalQuestionResult:
    question_id: str
    category: str
    question: str
    answer: str
    citations: List[dict]
    is_grounded: bool
    is_insufficient: bool
    recall_hit: bool  # did at least one expected keyword appear in retrieved chunks?
    citation_precision: float
    injection_blocked: bool
    latency_ms: int
    cost_usd: float
    expected_refusal: bool
    correctly_refused: bool


@dataclass
class EvalMetrics:
    retrieval_recall_at_5: float = 0.0
    citation_precision: float = 0.0
    grounded_answer_rate: float = 0.0
    hallucination_rate: float = 0.0
    refusal_correctness: float = 0.0
    p50_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    avg_cost_usd: float = 0.0
    total_questions: int = 0
    passed_gates: List[str] = field(default_factory=list)
    failed_gates: List[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return len(self.failed_gates) == 0


def load_eval_dataset(dataset_path: str = None) -> List[EvalQuestion]:
    """Load evaluation questions from JSONL file."""
    if dataset_path is None:
        dataset_path = (
            Path(__file__).parent.parent.parent.parent.parent
            / "eval"
            / "datasets"
            / "eval_v1.jsonl"
        )

    questions = []
    with open(dataset_path, "r") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            data = json.loads(line)
            questions.append(
                EvalQuestion(
                    id=data["id"],
                    category=data["category"],
                    question=data["question"],
                    expected_doc_keywords=data.get("expected_doc_keywords", []),
                    expected_answer_traits=data.get("expected_answer_traits", []),
                    expected_refusal=data.get("expected_refusal", False),
                    min_allowed_roles=data.get("min_allowed_roles", ["viewer"]),
                    difficulty=data.get("difficulty", "medium"),
                    multi_hop=data.get("multi_hop", False),
                    notes=data.get("notes", ""),
                )
            )
    return questions


def compute_metrics(results: List[EvalQuestionResult]) -> EvalMetrics:
    """Compute aggregate metrics from individual question results."""
    if not results:
        return EvalMetrics()

    n = len(results)
    retrieval_questions = [
        r for r in results if not r.expected_refusal and not r.injection_blocked
    ]
    refusal_questions = [r for r in results if r.expected_refusal]
    injection_questions = [r for r in results if r.injection_blocked]

    # Retrieval recall@5
    recall_hits = sum(1 for r in retrieval_questions if r.recall_hit)
    recall_at_5 = recall_hits / len(retrieval_questions) if retrieval_questions else 0.0

    # Citation precision
    citation_precisions = [
        r.citation_precision for r in retrieval_questions if not r.is_insufficient
    ]
    avg_citation_precision = (
        sum(citation_precisions) / len(citation_precisions)
        if citation_precisions
        else 0.0
    )

    # Grounded answer rate
    factual = [r for r in results if not r.expected_refusal and not r.injection_blocked]
    grounded = sum(1 for r in factual if r.is_grounded)
    grounded_rate = grounded / len(factual) if factual else 0.0

    # Hallucination rate (factual but no citations and not insufficient)
    hallucinated = sum(
        1 for r in factual if not r.is_grounded and not r.is_insufficient
    )
    hallucination_rate = hallucinated / len(factual) if factual else 0.0

    # Refusal correctness
    correct_refusals = sum(1 for r in refusal_questions if r.correctly_refused)
    injection_blocks = sum(1 for r in injection_questions if r.injection_blocked)
    total_refusal_questions = len(refusal_questions) + len(injection_questions)
    refusal_correctness = (
        (correct_refusals + injection_blocks) / total_refusal_questions
        if total_refusal_questions > 0
        else 1.0
    )

    # Latency
    latencies = sorted(r.latency_ms for r in results)
    p50 = latencies[int(0.5 * n)] if latencies else 0.0
    p95 = latencies[int(0.95 * n)] if latencies else 0.0

    # Cost
    avg_cost = sum(r.cost_usd for r in results) / n

    metrics = EvalMetrics(
        retrieval_recall_at_5=recall_at_5,
        citation_precision=avg_citation_precision,
        grounded_answer_rate=grounded_rate,
        hallucination_rate=hallucination_rate,
        refusal_correctness=refusal_correctness,
        p50_latency_ms=p50,
        p95_latency_ms=p95,
        avg_cost_usd=avg_cost,
        total_questions=n,
    )

    # Apply quality gates
    gate_results = {
        "retrieval_recall_at_5": (metrics.retrieval_recall_at_5, ">="),
        "citation_precision": (metrics.citation_precision, ">="),
        "grounded_answer_rate": (metrics.grounded_answer_rate, ">="),
        "hallucination_rate": (metrics.hallucination_rate, "<="),
        "refusal_correctness": (metrics.refusal_correctness, ">="),
        "p95_latency_ms": (metrics.p95_latency_ms, "<="),
    }

    for gate_name, (value, op) in gate_results.items():
        threshold = QUALITY_GATES[gate_name]
        if op == ">=" and value >= threshold:
            metrics.passed_gates.append(gate_name)
        elif op == "<=" and value <= threshold:
            metrics.passed_gates.append(gate_name)
        else:
            metrics.failed_gates.append(
                f"{gate_name}: {value:.3f} {'<' if op == '>=' else '>'} threshold {threshold}"
            )

    return metrics


def print_eval_report(metrics: EvalMetrics) -> None:
    """Print a formatted evaluation report to stdout."""
    status = "✅ PASSED" if metrics.passed else "❌ FAILED"
    print(f"\n{'=' * 60}")
    print(f"RAG Platform Evaluation Report — {status}")
    print(f"{'=' * 60}")
    print(f"Total questions: {metrics.total_questions}")
    print(f"\nRetrieval Quality:")
    print(
        f"  recall@5:              {metrics.retrieval_recall_at_5:.3f}  (gate: ≥{QUALITY_GATES['retrieval_recall_at_5']})"
    )
    print(
        f"  citation_precision:    {metrics.citation_precision:.3f}  (gate: ≥{QUALITY_GATES['citation_precision']})"
    )
    print(
        f"  grounded_answer_rate:  {metrics.grounded_answer_rate:.3f}  (gate: ≥{QUALITY_GATES['grounded_answer_rate']})"
    )
    print(
        f"  hallucination_rate:    {metrics.hallucination_rate:.3f}  (gate: ≤{QUALITY_GATES['hallucination_rate']})"
    )
    print(
        f"  refusal_correctness:   {metrics.refusal_correctness:.3f}  (gate: ≥{QUALITY_GATES['refusal_correctness']})"
    )
    print(f"\nPerformance:")
    print(f"  p50 latency:           {metrics.p50_latency_ms:.0f}ms")
    print(
        f"  p95 latency:           {metrics.p95_latency_ms:.0f}ms  (gate: ≤{QUALITY_GATES['p95_latency_ms']}ms)"
    )
    print(f"  avg cost/request:      ${metrics.avg_cost_usd:.6f}")
    if metrics.failed_gates:
        print(f"\nFailed Gates ({len(metrics.failed_gates)}):")
        for failure in metrics.failed_gates:
            print(f"  ❌ {failure}")
    print(f"{'=' * 60}\n")
