# Service Level Objectives (SLOs)

These metrics are tracked via Prometheus and visualized in Grafana. Any breach triggers a PagerDuty alert to the on-call engineer.

| SLI (Indicator) | SLO (Target) | Measurement Window | Action on Breach |
| :--- | :--- | :--- | :--- |
| **P95 API Latency** | < 4,000 ms | 5 minutes | Scale API/Worker replicas; Enable LLM Fallback (OpenAI). |
| **Availability** | 99.9% | 30 days | Investigate Gateway/DB connectivity. |
| **Cache Hit Rate** | > 15% | 1 hour | Verify Redis health. |
| **Hallucination Rate** | < 3% | PR / Release | Block release; Tune `RERANK_TOP_K` or Composer prompt. |
| **Citation Precision** | > 95% | PR / Release | Block release; Adjust Verifier threshold. |
