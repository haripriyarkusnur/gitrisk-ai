# Architecture

```mermaid
flowchart LR
  GH[GitHub] -- signed webhook --> API[FastAPI]
  API -- job row --> PG[(PostgreSQL + pgvector)]
  API -- job id --> R[(Redis)]
  R --> W[Celery worker]
  W -- archive, diff --> GH
  W --> CI[Code intelligence]
  CI --> RISK[Risk scoring]
  RISK --> INV[LangGraph investigation]
  PG -- similar incidents --> INV
  INV <-. drafts prose .-> LLM[OpenAI or Gemini, optional]
  INV --> PG
  CI -- graph --> N[(Neo4j)]
  W -- check run --> GH
  UI[React dashboard] --> API
  API --> N
```

## Components

| Folder | Responsibility |
|---|---|
| `code_intelligence/` | Parse, compare versions, build the graph, find impact. No I/O. |
| `ml/` | Feature definitions, simulation, training, registry, rules, drift. |
| `ai_engine/` | Evidence list, incident comparability, LLM drafting and validation, embeddings. |
| `backend/app/` | API, access control, GitHub client, job pipeline, storage. |
| `frontend/` | Dashboard. |

## Life of a job

`queued → running → completed`, or `retrying → running` after a temporary failure, or `failed`. A job whose commit is no longer the head becomes `superseded` before any work is done.

- **Commit binding.** Each analysis stores its commit. "Latest" always means the newest analysis of the pull request's current head.
- **Idempotency.** The delivery id and the job commit together. One commit gets one automatic analysis, enforced by a unique constraint.
- **Claiming.** A conditional update moves a job to `running`, so a job delivered twice runs once.
- **Retries.** Four attempts with exponential backoff and jitter, honouring GitHub's `Retry-After`. Permanent errors fail at once.
- **Recovery.** The job row is the source of truth. A scheduler requeues jobs lost between the database and Redis, or by a dead worker.
- **Publishing.** A retry after a publishing failure reuses the finished report.

## Observability

Logs are JSON lines with analysis id, commit, attempt and duration. `/metrics` exposes job counts by status, and `/healthz` checks the database. Both stay on the internal network.

## Known limits

- Graphs are stored per commit and are not pruned yet. Plan a retention job before heavy use.
- The login limiter counts per process. Put a shared limiter in front when running several API instances.
