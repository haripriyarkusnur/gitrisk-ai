# Requirements status

Tracks the client's requirements (version 1.0) against the code. "Tested" means an automated test covers it.

| Requirement | Status | Notes |
|---|---|---|
| FR-001 GitHub integration | Built, tested against a fake GitHub | Not yet installed on a real organization. Reading real public pull requests works. |
| FR-002 Change intelligence | Built, tested | Python and TypeScript |
| FR-003 Dependency graph | Built, tested on Neo4j and SQL | One repository at a time |
| FR-004 ML risk | Built, tested | Pipeline tested on simulated outcomes. The application serves only a model trained on real ones, so rules set the risk for now |
| FR-005 Incident intelligence | Built, tested on pgvector | Default search matches words, not meaning |
| FR-006 AI investigation | Built, tested with a fake LLM | Not yet run against a live provider |
| FR-007 Dashboard | Built, tested in a browser | |
| Test coverage input | Built, tested | CI uploads LCOV reports |
| Docker, CI | Written | Not yet run |
| Cloud deployment | Prepared, not deployed | [HOSTING.md](HOSTING.md) covers Netlify, Render and Neon. This replaces Cloud Run and needs CTO approval |
| Demo video | Script ready (`npm run video`), recording not included yet | Uses simulated data and a simulated GitHub |

## Acceptance scenarios (PRD section 9)

| Scenario | Test in `backend/tests` |
|---|---|
| New pull request, modified function | `test_new_pull_request_is_analyzed_and_published` |
| New commit outdates the old result | `test_new_commit_outdates_the_previous_result` |
| Known callers displayed | `test_prd_payment_example` |
| Similar incident with source | `test_similar_incident_is_retrieved_with_its_source_and_simulated_ones_are_not` |
| High and low risk explained | `test_template_report_without_llm`, `test_low_risk_report_says_why` |
| Invalid LLM output | `test_invalid_or_invented_draft_is_sent_back`, `test_retries_are_bounded_and_fall_back` |
| GitHub API failure | `test_github_outage_is_retried`, `test_retries_are_bounded_then_marked_failed` |
| Duplicate webhook | `test_duplicate_and_out_of_order_webhooks` |
| Unauthorized organization | `test_other_organizations_get_404_everywhere` |
| Unsupported language | `test_unsupported_language_is_reported` |

## Measured performance

One Windows laptop with PostgreSQL 16, Neo4j 5.26, a Redis-compatible test server, one Celery worker and a local fake GitHub. This is a smoke test, not a load test.

| Target | Measured |
|---|---|
| Webhook acknowledged in under 2 s | 0.8 s for the first request, 15 ms at most for later events that need no analysis |
| Dashboard API under 500 ms | About 20 ms median, 111 ms at most |
| Analysis within 2 minutes | 10 s for the small demo repository; about 20 s for pull request 3139 of `encode/httpx`, read from GitHub |
