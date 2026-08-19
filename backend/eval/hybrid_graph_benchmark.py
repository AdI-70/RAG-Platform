"""Run the same hop-stratified questions through vector-only and hybrid RAG.

This is the Phase 5 portfolio benchmark. It deliberately calls the public API
twice per question, so authentication, routing, citation validation, latency,
and generation cost are measured as users experience them.

Usage (after `generate_hop_benchmark.py` and corpus ingestion):
    python eval/hybrid_graph_benchmark.py --api-key <JWT>
"""

from __future__ import annotations

import argparse
import json
import math
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import requests


DEFAULT_DATASET = Path(__file__).parent / "datasets" / "hop_stratified_v1.jsonl"
EXPECTED_BUCKETS = {"1": 20, "2": 20, "3": 20, "agg": 10, "oos": 10}


@dataclass
class QuestionResult:
    question_id: str
    hop_count: str
    retrieval_mode: str
    accurate: bool
    refused: bool
    latency_ms: int
    cost_usd: float
    error: str = ""


def load_dataset(path: Path) -> list[dict[str, Any]]:
    questions = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    buckets = Counter(str(question["hop_count"]) for question in questions)
    if len(questions) < 50 or any(buckets[name] != count for name, count in EXPECTED_BUCKETS.items()):
        raise ValueError(f"Expected the 80-question stratified set {EXPECTED_BUCKETS}; found {dict(buckets)}")
    return questions


def _keyword_accuracy(answer: str, question: dict[str, Any], refused: bool) -> bool:
    if question["expect_refusal"]:
        return refused
    normalized = answer.casefold()
    return all(keyword.casefold() in normalized for keyword in question["expected_keywords"])


def call_system(base_url: str, api_key: str, question: str, retrieval_mode: str) -> tuple[dict[str, Any], int]:
    started = time.perf_counter()
    response = requests.post(
        f"{base_url.rstrip('/')}/api/v1/query",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={"query": question, "top_k": 5, "debug": True, "retrieval_mode": retrieval_mode},
        timeout=120,
    )
    response.raise_for_status()
    return response.json(), int((time.perf_counter() - started) * 1000)


def percentile_95(values: list[int]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return float(ordered[min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)])


def summarise(results: list[QuestionResult]) -> dict[str, dict[str, float | int]]:
    grouped: dict[str, list[QuestionResult]] = defaultdict(list)
    for result in results:
        grouped[result.hop_count].append(result)
    summary = {}
    for bucket in ("1", "2", "3", "agg", "oos"):
        rows = grouped[bucket]
        summary[bucket] = {
            "questions": len(rows),
            "accuracy": sum(row.accurate for row in rows) / len(rows) if rows else 0.0,
            "p95_latency_ms": percentile_95([row.latency_ms for row in rows]),
            "mean_cost_usd": sum(row.cost_usd for row in rows) / len(rows) if rows else 0.0,
            "errors": sum(bool(row.error) for row in rows),
        }
    return summary


def markdown_report(vector: dict[str, dict[str, float | int]], hybrid: dict[str, dict[str, float | int]], ingestion_cost_usd: float) -> str:
    names = {"1": "1 hop", "2": "2 hop", "3": "3 hop", "agg": "Aggregation", "oos": "Out of scope"}
    lines = [
        "# Hybrid Graph RAG benchmark",
        "",
        "| Difficulty | Vector-only accuracy | Hybrid accuracy | Delta | Vector p95 | Hybrid p95 | Vector cost/query | Hybrid cost/query |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for bucket in ("1", "2", "3", "agg", "oos"):
        base, graph = vector[bucket], hybrid[bucket]
        delta = float(graph["accuracy"]) - float(base["accuracy"])
        lines.append(
            f"| {names[bucket]} | {float(base['accuracy']):.1%} | {float(graph['accuracy']):.1%} | {delta:+.1%} | "
            f"{float(base['p95_latency_ms']):.0f} ms | {float(graph['p95_latency_ms']):.0f} ms | "
            f"${float(base['mean_cost_usd']):.5f} | ${float(graph['mean_cost_usd']):.5f} |"
        )
    lines.extend([
        "",
        f"One-time graph ingestion cost: ${ingestion_cost_usd:.2f}.",
        "",
        "Accuracy uses the dataset's required-keyword rubric; out-of-scope accuracy requires a refusal. Review results with the corpus and model versions recorded alongside the JSON output.",
    ])
    return "\n".join(lines) + "\n"


def run(base_url: str, api_key: str, dataset: Path, ingestion_cost_usd: float) -> tuple[dict, str]:
    questions = load_dataset(dataset)
    by_mode: dict[str, list[QuestionResult]] = {"vector_only": [], "hybrid": []}
    for mode in by_mode:
        for question in questions:
            try:
                payload, latency = call_system(base_url, api_key, question["question"], mode)
                answer = payload.get("answer", "")
                refused = bool(payload.get("is_insufficient"))
                by_mode[mode].append(QuestionResult(
                    question_id=question["id"], hop_count=str(question["hop_count"]), retrieval_mode=mode,
                    accurate=_keyword_accuracy(answer, question, refused), refused=refused, latency_ms=latency,
                    cost_usd=float(payload.get("cost_usd", 0.0)),
                ))
            except Exception as exc:
                by_mode[mode].append(QuestionResult(
                    question_id=question["id"], hop_count=str(question["hop_count"]), retrieval_mode=mode,
                    accurate=False, refused=False, latency_ms=0, cost_usd=0.0, error=str(exc),
                ))
    vector_summary, hybrid_summary = summarise(by_mode["vector_only"]), summarise(by_mode["hybrid"])
    artifact = {
        "dataset": str(dataset), "question_count": len(questions), "ingestion_cost_usd": ingestion_cost_usd,
        "vector_only": vector_summary, "hybrid": hybrid_summary,
        "results": {mode: [asdict(row) for row in rows] for mode, rows in by_mode.items()},
    }
    return artifact, markdown_report(vector_summary, hybrid_summary, ingestion_cost_usd)


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark vector-only RAG against hybrid graph + vector RAG")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--api-key", required=True)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--graph-ingestion-cost-usd", type=float, default=0.0)
    parser.add_argument("--json-output", type=Path, default=Path("eval/results/hybrid_graph_benchmark.json"))
    parser.add_argument("--markdown-output", type=Path, default=Path("../docs/benchmark_results.md"))
    args = parser.parse_args()
    artifact, report = run(args.base_url, args.api_key, args.dataset, args.graph_ingestion_cost_usd)
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.markdown_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    args.markdown_output.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
