# Deployment

For Netlify, Render and Neon, follow [HOSTING.md](HOSTING.md).

## 1. Create the GitHub App

The easy way: once the server runs, open **Settings** and choose **Set up with GitHub**. It fills in everything below and stores the details encrypted. Do it again if `SECRET_KEY` or the site's address changes. On a live server only an admin of the first company can do this. The manual way:

In GitHub, open Settings > Developer settings > GitHub Apps > New GitHub App.

| Field | Value |
|---|---|
| Callback URL and Setup URL | `https://<host>/api/github/callback` |
| Request user authorization (OAuth) during installation | On |
| Webhook URL | `https://<host>/webhooks/github` |
| Webhook secret | A long random value |
| Permissions | Checks: write, Contents: read, Metadata: read, Pull requests: write |
| Events | Pull request |

GitHub disables the Setup URL while user authorization is on, and then sends people to the Callback URL. Generate a private key and a client secret, then set the `GITHUB_*` values in `.env`. Put the key on one line with `\n` between lines.

## 2. Run with Docker Compose

```bash
cp .env.example .env   # fill in SECRET_KEY, POSTGRES_PASSWORD, NEO4J_PASSWORD and GITHUB_*
docker compose up --build -d
docker compose exec api python -m backend.app.cli create-admin --org "Acme" --email you@acme.com --name "You"
```

The dashboard listens on `127.0.0.1:8080`. For real use, put a TLS proxy in front, then set `PUBLIC_URL` to the HTTPS address and `ENVIRONMENT=production`. Use only letters and digits in the two database passwords, because one becomes part of a URL.

Sign in, open Settings and choose **Connect GitHub**.

## 3. Google Cloud

| Part | Service |
|---|---|
| API and web images | Cloud Run services |
| Worker | Cloud Run worker pool (it has no HTTP port) |
| Scheduler | Cloud Run worker pool with exactly one instance |
| PostgreSQL | Cloud SQL for PostgreSQL 16 with pgvector |
| Redis | Memorystore |
| Neo4j | AuraDB or a VM |
| Secrets | Secret Manager |

Run `alembic upgrade head` as a Cloud Run job before each release. `nginx.conf` forwards to `http://api:8000`, so change that address to the API service's URL. This path has not been tried yet.

## Upgrades and backups

Deploy new images, run the migration, then restart the API and workers. Jobs in progress are requeued. Back up PostgreSQL. Neo4j holds only derived data, and analyzing a commit again rebuilds its graph.
