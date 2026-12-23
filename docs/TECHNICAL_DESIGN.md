# Technical design proposal

For the CTO's review (PRD section 14, Assignment 01). A working version accompanies this proposal, so each decision can be checked against running code. Decisions that need your approval are at the end.

## 1. The business problem

Review and CI answer "is this change correct on its own?". They do not answer "what else depends on it?". A pull request can pass every check and still break a service that calls the changed function. Engineers fill that gap by hand: they trace callers, remember old incidents and guess which tests matter.

GitRisk AI does that investigation for each commit and shows its evidence. People keep the release decision, so the GitHub check never blocks a merge.

## 2. Architecture

See [ARCHITECTURE.md](ARCHITECTURE.md). The rule behind it: facts, scores and prose come from separate modules. Parsers produce facts. A scorer produces the risk. The LLM writes prose about both and can change neither.

## 3. Extracting dependencies

Tree-sitter parses every Python and TypeScript file at the pull request's head commit. The builder then resolves each call to a definition through imports, re-exports, lexical scope, `self`, inheritance, and declared or constructed local types. Those links are **observed**. If only a method name matches, and it is unique in the repository, the link is **inferred** and labelled that way everywhere.

Impact is a reverse walk from the changed code, up to five steps, that keeps the path. Definitions the change deletes stay in the graph, so callers left behind are found.

Static analysis cannot see reflection, dependency injection by configuration, or calls between repositories. Each report says how many calls it could not resolve.

## 4. Building a training dataset

One row is one deployment. The label, `regression_within_7d`, is 1 when a production incident or rollback linked to the deployment started within 7 days of it. Teams record deployments and incidents through the API. `ml/data/export_observed.py` joins them to the features stored when the pull request was analyzed, so later knowledge cannot leak in.

With no history yet, the pipeline is exercised on a simulated dataset. See [ML_DESIGN.md](ML_DESIGN.md).

## 5. Keeping real and simulated data apart

| Kind | Source | Marking |
|---|---|---|
| GitHub observations | Webhooks and the GitHub API | Ordinary repositories |
| Production outcomes | `POST /api/deployments`, `POST /api/incidents` | `is_synthetic = false`; the API cannot set it to true |
| Simulated records | `ml/data/simulate.py`, `demo/` | `is_synthetic = true`, `data_source = simulated` |

Training refuses a file that mixes sources. A model's name starts with its data source. Simulated incidents and deployments are never used for a real repository. The dashboard labels every simulated item.

Reverted commits and failed CI runs are not labels, because neither proves a production failure.

## 6. The AI investigation

A LangGraph workflow gathers changes, impact, incidents and risk into a numbered evidence list, finds missing evidence and recommends tests. The LLM then drafts a summary and findings that must cite evidence numbers.

The draft is checked twice: against a strict Pydantic schema, and for any name, number or incident that is absent from the evidence. Rejected drafts go back with the reasons, up to three attempts. After that, a fixed template writes the text. Components, incidents, tests and the risk level are always copied from upstream modules.

The LLM receives names and facts, never source files. The text check catches invented identifiers and numbers. It cannot catch every misleading sentence, which is why findings link to their evidence.

## 7. Database

See [DATABASE_DESIGN.md](DATABASE_DESIGN.md).

## 8. GitHub authentication and webhooks

See [SECURITY.md](SECURITY.md). In short: short-lived installation tokens from a GitHub App, HMAC verification before parsing, and delivery ids stored in the same transaction as the job they create.

## 9. Timeline

The PRD estimates 6 to 8 weeks. Phases 1 to 8 now have a working first version. The remaining work depends on people and access:

| Work | Depends on |
|---|---|
| Install the GitHub App on a pilot repository | Organization owner, public HTTPS address |
| Deploy to the cloud | GCP project and credentials |
| Run with a real LLM and review its text | API key, approval to send code names to the provider |
| Record deployments and incidents | Pilot team, at least several months |
| Train on observed outcomes | About 100 recorded regressions, so that each split holds 20 |

## 10. Risks

| Risk | Response |
|---|---|
| Too few real failures to train on | Rules stay the default scorer. Training stops if any split has fewer than 20 failures. |
| Missed dependencies make a change look safe | Reports list what was not analyzed and never claim a change is safe. |
| Too many high ratings, so people ignore them | Weights live in one file. Review them against pilot outcomes. |
| Large repositories | Analysis reads at most 8,000 source files of up to 1 MB. Beyond that, incremental parsing is needed. |
| Incident search misses paraphrases | The offline embedder matches words only. Switch to a semantic one if policy allows. |

## Changes from the PRD that need approval

1. **Rules set the headline risk, not the ML model.** The model has only seen simulated outcomes. It runs alongside, clearly labelled. `RISK_SCORER=model` switches it on.
2. **Folder names use underscores** (`code_intelligence`, `ai_engine`), because Python cannot import names with hyphens.
3. **SQLite and an in-process queue for local development.** Production uses the approved PostgreSQL, Neo4j, Redis and Celery. CI is set up to test both.
4. **A user belongs to one organization.** This keeps tenant isolation simple.
