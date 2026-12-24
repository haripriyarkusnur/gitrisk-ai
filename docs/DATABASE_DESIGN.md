# Database design

PostgreSQL 16 with pgvector. Models: `backend/app/models/tables.py`. Migrations: `infrastructure/migrations`.

```mermaid
erDiagram
  organizations ||--o{ users : has
  organizations ||--o{ installations : claims
  installations ||--o{ repositories : grants
  organizations ||--o{ repositories : owns
  repositories ||--o{ repository_grants : "limits access"
  users ||--o{ repository_grants : receives
  repositories ||--o{ pull_requests : contains
  pull_requests ||--o{ analyses : "one per commit and run"
  repositories ||--o{ graph_snapshots : "one per commit"
  repositories ||--o{ coverage_reports : "one per commit"
  repositories ||--o{ deployments : releases
  deployments ||--o{ incidents : causes
  organizations ||--o{ audit_events : records
```

| Decision | Reason |
|---|---|
| `org_id` on tenant tables | Every read can filter by organization without a join. |
| Unique `(pull_request_id, head_sha, run)` | One automatic analysis per commit. Manual re-runs increment `run`. |
| Reports stored as JSONB | A report is written once and read whole. Fields used in filters are columns. |
| `features` stored per analysis | Training uses what was known then. |
| `embedder` beside each embedding | Vectors from different embedders are never compared. |
| `webhook_deliveries` keyed by GitHub's id | Duplicate deliveries are rejected by the primary key. |
| 64-bit GitHub ids | Check run and comment ids exceed 32 bits. |

Incident search filters by organization first, then sorts by exact cosine distance. That is fast for thousands of incidents per organization. Add an HNSW index if volumes grow far beyond that.
