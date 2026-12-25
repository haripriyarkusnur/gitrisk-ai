# Hosting on Netlify, Render and Neon

| Part | Host | File |
|---|---|---|
| Dashboard | Netlify | `netlify.toml` |
| Backend and analysis | Render | `render.yaml` |
| Database | Neon | none |
| Dependency graph | Neo4j Aura | none |

Browsers talk only to Netlify, which passes `/api` requests to Render. GitHub sends webhooks straight to Render.

The PRD names Google Cloud Run. This setup replaces it, so get the CTO's approval first. Get the client's permission before analyzing their code too: names and relationships go to Neo4j, and parts of the change go to Gemini.

Type keys only into the hosts' settings pages. Never put them in code, git or chat.

## 1. Neon

1. Create a project in the region nearest to Render's (`singapore` in `render.yaml`).
2. Open **Connect**, turn **Connection pooling** off, and copy the `postgresql://...` address.

## 2. Render

1. Choose **New > Blueprint** and pick the `gitrisk-ai` repository.
2. Fill in the values it asks for:

| Key | Value |
|---|---|
| `PUBLIC_URL` | `https://example.com` for now. Step 4 replaces it |
| `DATABASE_URL` | The Neon address |
| `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD` | From your `.env` |
| `LLM_API_KEY` | From your `.env` |
| `GITHUB_TOKEN` | A fine-grained GitHub token with **Public repositories** access and no other permission. Without it, pasted links share 60 GitHub requests an hour with other Render users |

3. After it deploys, open `https://<render-address>/livez`. It should show `{"status":"ok"}`.

Each start updates the database tables first.

## 3. Netlify

1. Choose **Add new project > Import an existing project** and pick the repository. `netlify.toml` fills in the build settings.
2. Before deploying, add the environment variable `BACKEND_URL` with the Render address, for example `https://gitrisk-api.onrender.com`.
3. Deploy, then copy the Netlify address.

## 4. Connect the two and create the first admin

1. In Render, open the service's **Environment** page, set `PUBLIC_URL` to the Netlify address and save.
2. Open the Netlify address, choose **Create a company** and fill in the form. You become its admin.

Do this straight away. A live server lets only the **first** visitor create a company, and then closes. Add everyone else on the **Organization** page. To let anyone create a company, set `OPEN_SIGNUP` to `true` in Render. Every company then uses your Gemini and Neo4j accounts.

## 5. GitHub App

1. Sign in at the Netlify address as the admin of the first company and open **Settings**.
2. Choose **Set up with GitHub**, then **Create GitHub App** on GitHub. The details are saved for you.
3. Choose **Connect GitHub** and install the App only on the repositories you want analyzed.

The details are encrypted with `SECRET_KEY`. If you change that key or the site's address, set this up again. Values set as `GITHUB_*` environment variables win over these. See [DEPLOYMENT.md](DEPLOYMENT.md) for the manual way.

## Limits

- **Render's free plan sleeps after 15 idle minutes** and takes about a minute to wake. The first page load can fail, and GitHub webhooks that arrive while it sleeps can be lost. Redeliver them from the App's **Advanced** page. For real use, change `plan` to `0.5c-512mb` in `render.yaml`.
- **Memory:** the backend used about 300 MB analyzing a medium project on Windows. Render's two smallest plans have 512 MB. If it restarts during analysis, use a larger plan.
- **One server only.** The API runs the analyses itself, so keep `numInstances: 1`. To grow, use Redis and separate workers as in `docker-compose.yml`.
- **Neon's free plan** also sleeps when idle, which adds a short delay to the first request.
