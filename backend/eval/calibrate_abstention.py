"""
Abstention Threshold Calibration
================================

Sweeps different confidence thresholds against the golden dataset to find the 
optimal point that maximizes true abstentions (for 'no_answer' and 'ambiguous' 
questions) while minimizing false abstentions (for other questions).

Outputs a calibration table to the terminal and saves to JSON.
"""
import argparse
import json
import time
from pathlib import Path
from typing import List, Dict

import requests

STRATEGIES = ["fixed"]
MODES = ["hybrid"]
THRESHOLDS = [0.05, 0.10, 0.15, 0.20, 0.25, 0.30]

def call_rag_pipeline_with_threshold(
    base_url: str,
    api_key: str,
    question: str,
    threshold: float
) -> dict:
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "query": question,
        "tenant_id": "eval",
        "top_k": 5,
        "debug": True,
        "chunking_strategy": "fixed",
        "retrieval_mode": "hybrid",
        "abstention_threshold": threshold,
    }
    resp = requests.post(
        f"{base_url}/api/v1/query",
        headers=headers,
        json=payload,
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()


def calibrate(dataset_path: str, base_url: str, api_key: str):
    with open(dataset_path) as f:
        raw = json.load(f)

    questions = raw["questions"]
    print(f"\nSweeping thresholds {THRESHOLDS} across {len(questions)} questions...")
    print(f"Dataset path: {dataset_path}")
    print(f"Target API: {base_url}\n")
    
    # Store results: {threshold: {"true_abstain": 0, "false_abstain": 0, "true_answer": 0, "false_answer": 0}}
    results = {t: {"true_abstain": 0, "false_abstain": 0, "true_answer": 0, "false_answer": 0} for t in THRESHOLDS}
    
    total_should_abstain = sum(1 for q in questions if q.get("type") in ["no_answer", "ambiguous"])
    total_should_answer = len(questions) - total_should_abstain

    for t in THRESHOLDS:
        print(f"Testing threshold {t:.2f}...")
        for i, q in enumerate(questions, 1):
            should_abstain = q.get("type") in ["no_answer", "ambiguous"]
            
            try:
                resp = call_rag_pipeline_with_threshold(base_url, api_key, q["question"], t)
                did_abstain = resp.get("is_insufficient", False) or resp.get("answer", "").startswith("INSUFFICIENT_CONTEXT")
                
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
                print(f"  Error on Q{q.get('id', i)}: {e}")
                
        # Sleep slightly between sweeps
        time.sleep(1)

    print("\n" + "="*70)
    print("  Abstention Calibration Table")
    print("="*70)
    print(f"  {'Threshold':<10} {'True Abstain':<15} {'False Abstain':<15} {'False Answer (Hallucination)':<30}")
    print("  " + "-"*68)
    
    for t in THRESHOLDS:
        r = results[t]
        ta_rate = (r["true_abstain"] / total_should_abstain) * 100 if total_should_abstain else 0
        fa_rate = (r["false_abstain"] / total_should_answer) * 100 if total_should_answer else 0
        hal_rate = (r["false_answer"] / total_should_abstain) * 100 if total_should_abstain else 0
        
        print(f"  {t:<10.2f} {r['true_abstain']}/{total_should_abstain} ({ta_rate:>5.1f}%)   {r['false_abstain']}/{total_should_answer} ({fa_rate:>5.1f}%)   {r['false_answer']}/{total_should_abstain} ({hal_rate:>5.1f}%)")
        
    print("="*70 + "\n")
    
    output_file = Path(dataset_path).parent / "abstention_calibration.json"
    with open(output_file, "w") as f:
        json.dump(results, f, indent=2)
    print(f"Detailed results saved to {output_file}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Calibrate Abstention Thresholds")
    parser.add_argument("--dataset", default="eval/rag_golden.json")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--api-key", default="")
    args = parser.parse_args()

    calibrate(
        dataset_path=args.dataset,
        base_url=args.base_url,
        api_key=args.api_key,
    )
