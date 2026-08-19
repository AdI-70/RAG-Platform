#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# demo.sh — One-command RAG Platform Demo
#
# What it does:
#   1. Starts all services via Docker Compose (Postgres, Qdrant, Redis, API, Workers)
#   2. Waits for the API to be healthy
#   3. Creates a demo tenant + user and gets an auth token
#   4. Ingests all 12 corpus documents
#   5. Waits for ingestion jobs to complete
#   6. Runs the evaluation suite (retrieval mode — fast, no LLM judge)
#   7. Prints the final Recall@5 and MRR metrics
#
# Usage:
#   ./scripts/demo.sh
#   DEMO_MODE=full ./scripts/demo.sh   # Enables LLM-judge metrics (slower)
#
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
INFRA_DIR="$PROJECT_ROOT/infra"
BACKEND_DIR="$PROJECT_ROOT/backend"
CORPUS_DIR="$PROJECT_ROOT/corpus"

API_BASE="http://localhost:8000"
DEMO_EMAIL="demo@ragplatform.local"
DEMO_PASSWORD="DemoPass123!"
DEMO_TENANT="demo"
EVAL_MODE="${DEMO_MODE:-retrieval}"

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

log()  { echo -e "${GREEN}[demo]${NC} $*"; }
warn() { echo -e "${YELLOW}[demo]${NC} $*"; }
fail() { echo -e "${RED}[demo] ERROR:${NC} $*"; exit 1; }

# ── Step 1: Start services ────────────────────────────────────────────────────
log "Starting services..."
cd "$INFRA_DIR"
docker compose up -d --build --quiet-pull

# ── Step 2: Wait for API health ───────────────────────────────────────────────
log "Waiting for API health check..."
MAX_WAIT=120
WAITED=0
until curl -sf "$API_BASE/health" > /dev/null 2>&1; do
    if [ $WAITED -ge $MAX_WAIT ]; then
        fail "API did not become healthy within ${MAX_WAIT}s"
    fi
    sleep 2
    WAITED=$((WAITED + 2))
    echo -n "."
done
echo ""
log "API is healthy (${WAITED}s)"

# ── Step 3: Auth — create demo user and get token ─────────────────────────────
log "Setting up demo user..."
REGISTER_RESP=$(curl -sf -X POST "$API_BASE/api/v1/auth/register" \
  -H "Content-Type: application/json" \
  -d "{\"email\":\"$DEMO_EMAIL\",\"password\":\"$DEMO_PASSWORD\",\"tenant_id\":\"$DEMO_TENANT\"}" \
  2>/dev/null || echo '{"detail":"already_exists"}')

TOKEN_RESP=$(curl -sf -X POST "$API_BASE/api/v1/auth/token" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=$DEMO_EMAIL&password=$DEMO_PASSWORD")
API_TOKEN=$(echo "$TOKEN_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

if [ -z "$API_TOKEN" ]; then
    fail "Failed to obtain auth token"
fi
log "Auth token obtained"

# ── Step 4: Ingest corpus documents ──────────────────────────────────────────
log "Ingesting corpus documents from: $CORPUS_DIR"
JOB_IDS=()

for file in "$CORPUS_DIR"/*.md "$CORPUS_DIR"/*.txt "$CORPUS_DIR"/*.html "$CORPUS_DIR"/*.pdf; do
    [ -f "$file" ] || continue
    filename=$(basename "$file")
    
    INGEST_RESP=$(curl -sf -X POST "$API_BASE/api/v1/ingest/upload" \
      -H "Authorization: Bearer $API_TOKEN" \
      -F "file=@$file" \
      -F "tenant_id=$DEMO_TENANT" \
      2>/dev/null || echo '{"job_id":""}')
    
    JOB_ID=$(echo "$INGEST_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('job_id',''))" 2>/dev/null || echo "")
    
    if [ -n "$JOB_ID" ]; then
        JOB_IDS+=("$JOB_ID")
        log "  Queued: $filename → job $JOB_ID"
    else
        warn "  Failed to queue: $filename"
    fi
done

log "Queued ${#JOB_IDS[@]} ingestion jobs"

# ── Step 5: Wait for all jobs to complete ────────────────────────────────────
if [ ${#JOB_IDS[@]} -gt 0 ]; then
    log "Waiting for ingestion jobs..."
    MAX_INGEST_WAIT=300
    INGEST_WAITED=0
    
    while true; do
        ALL_DONE=true
        for job_id in "${JOB_IDS[@]}"; do
            STATUS=$(curl -sf "$API_BASE/api/v1/ingest/jobs/$job_id" \
              -H "Authorization: Bearer $API_TOKEN" 2>/dev/null | \
              python3 -c "import sys,json; print(json.load(sys.stdin).get('status','unknown'))" 2>/dev/null || echo "unknown")
            
            if [[ "$STATUS" != "done" && "$STATUS" != "failed" ]]; then
                ALL_DONE=false
                break
            fi
        done
        
        if $ALL_DONE; then
            log "All ingestion jobs completed (${INGEST_WAITED}s)"
            break
        fi
        
        if [ $INGEST_WAITED -ge $MAX_INGEST_WAIT ]; then
            warn "Ingestion timeout after ${MAX_INGEST_WAIT}s — proceeding with evaluation"
            break
        fi
        
        sleep 5
        INGEST_WAITED=$((INGEST_WAITED + 5))
        echo -n "."
    done
    echo ""
fi

# ── Step 6: Run evaluation ────────────────────────────────────────────────────
log "Running RAG evaluation (mode: $EVAL_MODE)..."
cd "$BACKEND_DIR"

python3 eval/evaluator.py \
    --dataset eval/rag_golden.json \
    --base-url "$API_BASE" \
    --api-key "$API_TOKEN" \
    --mode "$EVAL_MODE" \
    --output eval/demo_eval_results.json

# ── Step 7: Summary ───────────────────────────────────────────────────────────
log "Demo complete!"
log ""
log "  Services running at:"
log "    API       → $API_BASE"
log "    API Docs  → $API_BASE/docs"
log "    Flower    → http://localhost:5555"
log "    Grafana   → http://localhost:3001"
log ""
log "  Evaluation results: $BACKEND_DIR/eval/demo_eval_results.json"
log ""
log "  To run the full benchmark (chunking + retrieval comparison):"
log "    cd $BACKEND_DIR"
log '    python eval/benchmark.py --base-url http://localhost:8000 --api-key <token>'
log ""
log "  To stop all services:"
log "    cd $INFRA_DIR && docker compose down"
