# Ingestion Failures Runbook

## Description
This runbook covers how to respond when document ingestion Celery tasks are failing or stuck in `queued` status.

## Symptoms
- UI shows documents stuck in "processing" for > 5 minutes.
- Error logs from Celery worker: `Embedding API Error` or `Elasticsearch Connection Refused`.

## Triage Steps
1. **Check the Celery Worker Status**
   - Run `docker-compose logs --tail=100 worker`.
   - If the worker is out of memory (OOMKilled), increase the memory limit or reduce `worker_max_tasks_per_child` to cycle memory more aggressively.

2. **Check Embedding API Quotas**
   - If the error is a `429 Too Many Requests` from Gemini/OpenAI, we have hit our rate limit.
   - *Action:* The Celery tasks have exponential backoff configured. Let them wait. If it persists, upgrade the provider tier.

3. **Check Elasticsearch Health**
   - Ensure Elasticsearch is accepting writes: `curl http://localhost:9200/_cluster/health`
   - If ES is in read-only mode (due to disk space issues), clear space and execute:
     `curl -X PUT "localhost:9200/_all/_settings" -H 'Content-Type: application/json' -d'{"index.blocks.read_only_allow_delete": null}'`

4. **Re-triggering Jobs**
   - Failed jobs can be restarted by manually updating the `IngestionJob` status to `queued` and re-dispatching the task via the Celery CLI.
