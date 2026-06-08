# Latency Spikes Runbook

## Description
This runbook covers how to respond when p95 latency for the `/api/v1/query` endpoint exceeds the 4,000ms SLA.

## Symptoms
- Prometheus alerts firing: `HighQueryLatency`
- Grafana dashboard showing spikes in generation or retrieval phases.

## Triage Steps
1. **Check the Cache Hit Rate**
   - Query Prometheus for `redis_cache_hits_total`. If the hit rate has dropped to 0, Redis might be down.
   - Verify Redis connectivity: `redis-cli ping`

2. **Check LLM Provider Status**
   - Look at the latency breakdown in the `debug_info`. Is the delay in the `generation` step?
   - If yes, check the status page for Google Gemini / OpenAI. 
   - *Action:* If primary provider is degraded, update `LLM_PRIMARY_PROVIDER=openai` in `.env` and restart the backend.

3. **Check Cross-Encoder Reranker CPU Usage**
   - Reranking is CPU intensive. If concurrent requests spike, the worker thread pool might be exhausted.
   - *Action:* Increase the number of `uvicorn` workers, or deploy more replicas. Reduce `RERANK_TOP_K` to 3 temporarily if under severe load.
