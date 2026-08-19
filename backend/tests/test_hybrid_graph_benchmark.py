"""Offline checks for the Phase 5 dataset and reporting artifact."""

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from eval.hybrid_graph_benchmark import load_dataset, markdown_report, summarise, QuestionResult


DATASET = Path(__file__).parent.parent / "eval" / "datasets" / "hop_stratified_v1.jsonl"


def test_hop_benchmark_has_required_stratification():
    rows = load_dataset(DATASET)
    assert len(rows) == 80


def test_summary_and_markdown_include_all_required_buckets():
    rows = [
        QuestionResult("a", "1", "vector_only", True, False, 100, 0.01),
        QuestionResult("b", "2", "vector_only", False, False, 150, 0.01),
        QuestionResult("c", "3", "vector_only", True, False, 200, 0.01),
        QuestionResult("d", "agg", "vector_only", True, False, 120, 0.01),
        QuestionResult("e", "oos", "vector_only", True, True, 110, 0.01),
    ]
    summary = summarise(rows)
    report = markdown_report(summary, summary, 1.25)
    assert summary["1"]["accuracy"] == 1.0
    assert "3 hop" in report
    assert "One-time graph ingestion cost: $1.25" in report
