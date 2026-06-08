# Nexus AI — Enterprise RAG Platform

> **A production-ready Retrieval-Augmented Generation platform** with hybrid search, dynamic LLM routing, and an enterprise-grade React dashboard.

---

## 🌟 Features

| Area | What's implemented |
|---|---|
| **Hybrid LLM Routing** | Auto, Gemini 1.5 Pro, GPT-4o, Claude 3.5, Llama 3 (local/private) — switchable per message |
| **Hybrid Search** | Dense vector search (pgvector) + sparse BM25 (Elasticsearch) with cross-encoder reranking |
| **Document Ingestion** | Async Celery workers, chunking, embedding, indexed to both stores |
| **Enterprise UI** | Collapsible sidebar, source panel, typing indicator, per-response model label, click-to-jump source chips |
| **Safety & Audit** | Injection detection, output safety scan, full audit log per query |
| **Monitoring** | Prometheus + Grafana dashboards, Celery Flower task monitor |

---

## ⚠️ Known Limitations & Roadmap

The following items are consciously deferred and tracked for future work:

| # | Issue | Current state | Planned fix |
|---|---|---|---|
| 1 | **TailwindCSS v4 (alpha)** | Using v4 PostCSS plugin | Migrate to Tailwind v3 stable before production deploy |
| 2 | **No SSE streaming** | Responses are full-response (blocking `fetch`) | Add `/api/v1/query/stream` FastAPI `StreamingResponse` + `EventSource` in frontend |
| 3 | **Elasticsearch for BM25** | Heavy ~1 GB service just for sparse search | Evaluate Qdrant (native dense+sparse) or Typesense as single-store replacement |
| 4 | **No `/components` dir** | Shared UI lives inline in page files | Extract `Avatar`, `SourceChip`, `Btn`, `TypingDots` into `src/components/` |
| 5 | **Manual Alembic migrations** | Must be run by hand after container start | Add `alembic upgrade head` to Docker `CMD` or a dedicated `migrate` service in compose |
| 6 | **Podman as default** | Used for rootless/Windows dev convenience | Switch default docs and CI to Docker; keep Podman as opt-in |

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────┐
│        React Frontend (Vite)            │
│  NexusDashboard: sidebar · chat · panel │
└──────────────┬──────────────────────────┘
               │ HTTP/REST (localhost:8000)
┌──────────────▼──────────────────────────┐
│       FastAPI Backend (Python 3.11)     │
│  /api/v1/query → GenerationPipeline     │
│  LLMClient: gemini / openai / ollama    │
└──────┬──────────────┬────────────────────┘
       │              │
┌──────▼─────┐  ┌─────▼──────────────────┐
│ PostgreSQL │  │   Elasticsearch 8      │
│ + pgvector │  │   (BM25 sparse search) │
│ (dense)    │  └────────────────────────┘
└────────────┘
       │ async tasks
┌──────▼──────────────────────────────────┐
│  Celery + Redis (ingestion queue)       │
│  Ollama (local LLM, port 11434)         │
└─────────────────────────────────────────┘
```

---

## 📁 Project Layout

```
rag-platform/
├── backend/
│   ├── app/
│   │   ├── api/v1/          # REST endpoints: auth, query, documents
│   │   ├── core/            # Config, security, logging, cache
│   │   ├── db/              # SQLAlchemy models, Alembic migrations
│   │   ├── generation/      # LLM client, prompt builder, safety, citations
│   │   │   └── llm_client.py  # Routing: auto / gemini / openai / ollama
│   │   └── retrieval/       # Dense + sparse retrieval, reranker, pipeline
│   └── Dockerfile
├── frontend/
│   └── src/
│       ├── pages/
│       │   ├── Chat.tsx       # NexusDashboard (full-screen, self-contained)
│       │   ├── Documents.tsx  # Knowledge base management
│       │   └── AdminDashboard.tsx
│       ├── App.tsx            # Router: Chat gets full viewport, others use shell
│       └── index.css          # Tailwind + CSS custom properties
├── infra/
│   ├── docker-compose.yml   # All services: postgres, es, redis, api, worker, ollama
│   ├── .env.example         # Copy to .env and fill in secrets
│   └── prometheus.yml
└── README.md
```

---

## 🚀 Quick Start

### Prerequisites
- Node.js 18+ and npm
- Python 3.11+
- Docker Desktop **or** Podman Desktop (either works)

### 1 — Configure secrets

```bash
cd infra
cp .env.example .env
```

Edit `.env`:
```env
SECRET_KEY=your-random-secret-key-here
GEMINI_API_KEY=your-gemini-key
OPENAI_API_KEY=your-openai-key
POSTGRES_PASSWORD=change-this
```

### 2 — Boot infrastructure

```bash
# Docker
docker compose -f infra/docker-compose.yml up -d

# Podman (rootless alternative)
cd infra && podman-compose up -d
```

Wait ~30 seconds for Elasticsearch and Postgres to be healthy.

### 3 — Apply database migrations

> ⚠️ **Roadmap item #5** — this step will be automated in a future release.

```bash
docker exec rag_api alembic upgrade head
# or for Podman:
podman-compose -f infra/docker-compose.yml exec api alembic upgrade head
```

### 4 — Start the frontend

```bash
cd frontend
npm install
npm run dev
```

### 5 — Open the app

| Service | URL |
|---|---|
| **Nexus AI UI** | http://localhost:5173 (or 5174 if 5173 is busy) |
| **API Swagger** | http://localhost:8000/docs |
| **Grafana** | http://localhost:3001 (admin / admin123) |
| **Celery Flower** | http://localhost:5555 |
| **Prometheus** | http://localhost:9090 |

---

## 🧠 Usage

1. Open the UI. The **NexusDashboard** loads immediately.
2. Pick a model from the **top-bar dropdown** (Auto, Gemini, GPT-4o, Llama local…).
3. Upload documents via **Knowledge Base** (`/documents`).
4. Ask questions in chat. Click any **source chip** on an AI reply to jump the retrieved chunk into the right-hand **Sources Panel**.
5. Session stats (chunks, latency, relevance) are shown live in the panel.

---

## 🔑 Environment Variables

| Variable | Required | Description |
|---|---|---|
| `SECRET_KEY` | ✅ | JWT signing secret — generate with `openssl rand -hex 32` |
| `GEMINI_API_KEY` | Cloud only | Google Gemini API key |
| `OPENAI_API_KEY` | Cloud only | OpenAI API key |
| `POSTGRES_USER` | ✅ | Database user (default: `raguser`) |
| `POSTGRES_PASSWORD` | ✅ | Database password |
| `POSTGRES_DB` | ✅ | Database name (default: `ragplatform`) |
| `REDIS_URL` | auto-set | Set by compose; override for external Redis |
| `ELASTICSEARCH_URL` | auto-set | Set by compose; override for external ES |
| `OLLAMA_BASE_URL` | optional | Default `http://ollama:11434` |

---

## 🛠️ Troubleshooting

**"Failed to communicate with the backend"**
```bash
# Check if API container is running and healthy
docker ps | grep rag_api
docker logs rag_api --tail 50
```

**Elasticsearch fails to start (exit code 137)**
→ Out of memory. Increase Docker Desktop memory to at least 4 GB in Settings → Resources.

**Ollama model not found**
```bash
docker exec -it rag_ollama ollama pull llama3
# or for vision tasks:
docker exec -it rag_ollama ollama pull llava
```

**Port 5173 already in use**
→ Vite will auto-bump to 5174. Check the terminal output for the actual URL.

---

## 📜 License

Proprietary — for internal enterprise use.
