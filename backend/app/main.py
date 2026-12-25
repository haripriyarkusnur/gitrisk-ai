from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text

from backend.app.api import analysis, auth, coverage, github, records, webhooks
from backend.app.api.deps import Db
from backend.app.core.config import get_settings
from backend.app.core.logging import configure_logging, log
from backend.app.models import Analysis, now
from backend.app.schemas.api import HealthOut
from backend.app.workers.queue import recover_jobs


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    if get_settings().task_backend == "inline":
        recover_jobs(everything=True)  # inline jobs die with the process
    yield


_internal = get_settings().internal_endpoints
app = FastAPI(
    title="GitRisk AI", version="0.1.0", lifespan=lifespan, openapi_url="/openapi.json" if _internal else None)
for module in (auth, github, analysis, coverage, records, webhooks):
    app.include_router(module.router)


@app.middleware("http")
async def observe(request: Request, call_next):
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log("request failed", logging.ERROR, exc_info=True, method=request.method, path=request.url.path)
        response = JSONResponse({"detail": "Internal server error"}, status_code=500)
    elapsed = round((time.perf_counter() - started) * 1000, 1)
    if request.url.path not in {"/healthz", "/livez"}:
        log("request", method=request.method, path=request.url.path, status=response.status_code, ms=elapsed)
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/livez", tags=["operations"])
def live() -> dict:
    """Is the process up? Leaves the database alone, so frequent checks do not keep a serverless one awake."""
    return {"status": "ok"}


@app.get("/healthz", tags=["operations"])
def health(db: Db) -> HealthOut:
    db.execute(text("SELECT 1"))
    return HealthOut(status="ok", database="ok", time=now())


@app.get("/metrics", tags=["operations"], include_in_schema=_internal)
def metrics(db: Db) -> Response:
    """Prometheus text format. Holds counts only; the bundled nginx does not expose this path."""
    if not _internal:
        raise HTTPException(404)
    lines = ["# TYPE gitrisk_analyses gauge"]
    for status, count in db.execute(select(Analysis.status, func.count()).group_by(Analysis.status)):
        lines.append(f'gitrisk_analyses{{status="{status}"}} {count}')
    return Response("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")
