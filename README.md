# GitRisk AI

GitRisk AI shows what a pull request could affect before you merge it. It connects to GitHub, traces the code that depends on a change, scores the risk, finds similar past incidents and suggests which tests to run. Every finding links to its evidence.

It supports Python and TypeScript. It advises and never blocks a merge.

![Risk report for a pull request](docs/images/detail.png)

## Try it locally

You need Python 3.12 or 3.13, [uv](https://docs.astral.sh/uv/) and Node 24. No Docker, API key or GitHub App is needed.

```bash
uv sync
uv run alembic upgrade head
uv run python -m backend.app.cli seed-demo        # prints the sign-in details
uv run uvicorn backend.app.main:app --port 8000
```

In a second terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173. The demo organization, its incidents and its deployments are simulated.

To work with real data, choose **Create a company** on the sign-in page, then paste the link of a public GitHub pull request, for example https://github.com/encode/httpx/pull/3139. A project link analyzes the newest commit that changed code. Nothing is posted to GitHub. Without a connected GitHub App, GitHub allows 60 requests an hour, and each analysis uses about 5 to 15.

To connect your own repositories, follow [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## What to know about the risk score

- The headline score comes from **fixed rules**. It is not a probability.
- The application uses **no machine learning model yet**. The one in `ml/models` was trained on simulated deployments to test the training pipeline, so the application ignores it.
- To get a useful model, record real deployments and incidents, then train on them. See [docs/ML_DESIGN.md](docs/ML_DESIGN.md).

## Limitations

- Calls made through reflection, configuration or another repository are not visible.
- Test coverage counts only if your CI uploads it. See [docs/API_DESIGN.md](docs/API_DESIGN.md).
- Incident search matches words by default. Set an embedding provider to match meaning.

## Tests

```bash
uv run ruff check .
uv run pytest
cd frontend && npm run build
npm test         # browser tests, needs Chrome
npm run video    # records docs/demo.webm, needs: npx playwright install ffmpeg
```

By default the tests use SQLite. Set `TEST_DATABASE_URL`, and `TEST_GRAPH_BACKEND=neo4j` with `NEO4J_PASSWORD`, to run them on the production stores. The tests delete all organizations in that database, so never point them at real data.

## Documentation

[Technical design](docs/TECHNICAL_DESIGN.md) · [Architecture](docs/ARCHITECTURE.md) · [Database](docs/DATABASE_DESIGN.md) · [API](docs/API_DESIGN.md) · [Machine learning](docs/ML_DESIGN.md) · [Security](docs/SECURITY.md) · [Deployment](docs/DEPLOYMENT.md) · [Requirements status](docs/PRD.md)
