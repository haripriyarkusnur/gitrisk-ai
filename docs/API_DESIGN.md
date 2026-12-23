# API

The running API documents itself at `/docs` (OpenAPI). In Docker, reach it from inside the network, because nginx only forwards `/api` and `/webhooks`.

Sessions use an HTTP-only cookie set by `POST /api/auth/login`. Anything outside the caller's organization or repository access returns 404.

| Method and path | Purpose | Roles |
|---|---|---|
| `POST /webhooks/github` | Receive GitHub events (signature required) | GitHub |
| `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/me` | Session | All |
| `GET /api/overview?days=` | Counts, trend, highest risk | All |
| `GET /api/pull-requests?q=&risk=&repository_id=&page=` | Search and filter | All |
| `GET /api/pull-requests/{id}` | Pull request with analysis history | All |
| `POST /api/pull-requests/{id}/analyses` | Analyze the current commit again | All |
| `GET /api/analyses/{id}` | Full result | All |
| `GET /api/analyses/compare?previous=&latest=` | Difference between two results | All |
| `GET /api/repositories` | Repositories | All |
| `PATCH /api/repositories/{id}` | Critical paths, comments, access | Admin |
| `GET /api/repositories/{id}/graph?focus=&depth=&search=&sha=` | Dependency graph | All |
| `GET /api/incidents?q=&component=&incident_type=&language=` | List, or similarity search with `q` | All |
| `POST /api/incidents`, `POST /api/deployments` | Record outcomes | Admin, tech lead, DevOps |
| `GET /api/models` | Metrics, versions, drift | All |
| `GET /api/settings` | Configuration status | All |
| `GET /api/github/install`, `GET /api/github/callback` | Connect GitHub | Admin |
| `GET /api/users`, `POST /api/users`, `GET /api/audit` | People and audit log | Admin |

## Recording an outcome

```bash
curl -b cookies.txt -H 'Content-Type: application/json' http://localhost:8080/api/deployments \
  -d '{"repository_id": 1, "commit_sha": "<40 characters>", "pull_request_number": 284, "deployed_at": "2026-12-01T10:00:00Z"}'
```

The response holds the deployment's `id`. Pass it as `deployment_id` when creating the incident that followed. Components are taken from the pull request's analysis when omitted.
