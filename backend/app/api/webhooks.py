from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.api.deps import audit
from backend.app.core.db import new_session
from backend.app.core.logging import log
from backend.app.core.security import valid_webhook_signature
from backend.app.integrations.github_app import webhook_secret
from backend.app.models import Installation, Repository, WebhookDelivery
from backend.app.services.pull_requests import record_event
from backend.app.services.repositories import upsert_repositories
from backend.app.workers.queue import enqueue

router = APIRouter(tags=["webhooks"])
ACTIONS = {"opened", "synchronize", "reopened", "edited"}
MAX_BODY = 25 * 1024 * 1024  # GitHub's own limit


@router.post("/webhooks/github", status_code=202)
async def github_webhook(request: Request) -> dict:
    if int(request.headers.get("content-length") or 0) > MAX_BODY:
        raise HTTPException(413, "Payload too large")
    body, secret = await request.body(), await run_in_threadpool(webhook_secret)
    if not valid_webhook_signature(body, request.headers.get("x-hub-signature-256"), secret):
        raise HTTPException(401, "Invalid signature")
    delivery, event = request.headers.get("x-github-delivery"), request.headers.get("x-github-event")
    if not delivery or not event:
        raise HTTPException(400, "Missing GitHub headers")
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise HTTPException(400, "The webhook content type must be application/json") from exc
    return await run_in_threadpool(_receive, delivery, event, payload)


def _receive(delivery: str, event: str, payload: dict) -> dict:
    for _ in range(2):  # a concurrent event can create the same pull request first; then read it and go on
        with new_session() as db:
            if db.get(WebhookDelivery, delivery) is not None:
                return {"status": "duplicate"}
            # The delivery id commits with the work it caused, so a failed attempt can be redelivered.
            db.add(WebhookDelivery(id=delivery, event=event))
            try:
                result, job = _handle(db, event, payload)
                db.commit()
            except IntegrityError:
                db.rollback()
                continue
        if job is not None:
            enqueue(job)
        log("webhook processed", delivery=delivery, github_event=event, action=payload.get("action"), result=result)
        return {"status": result, "analysis_id": job}
    raise HTTPException(503, "Conflicting deliveries; redeliver this event")


def _handle(db: Session, event: str, payload: dict) -> tuple[str, int | None]:
    installation_id = (payload.get("installation") or {}).get("id")
    installation = db.get(Installation, installation_id) if installation_id else None
    action = payload.get("action")
    if installation is None:
        return "ignored", None  # not linked to an organization yet
    if event == "installation" and action in {"deleted", "suspend", "unsuspend"}:
        db.execute(update(Repository).where(Repository.installation_id == installation.id).values(active=action == "unsuspend"))
        audit(db, installation.org_id, "github", f"installation.{action}", installation_id=installation.id)
        if action == "deleted":
            db.execute(update(Repository).where(Repository.installation_id == installation.id).values(installation_id=None))
            db.execute(delete(Installation).where(Installation.id == installation.id))
        return "updated", None
    if event == "installation_repositories":
        upsert_repositories(db, installation, payload.get("repositories_added", []))
        removed = [r["id"] for r in payload.get("repositories_removed", [])]
        db.execute(update(Repository).where(
            Repository.installation_id == installation.id, Repository.github_id.in_(removed)).values(active=False))
        return "updated", None
    if event != "pull_request" or action not in ACTIONS:
        return "ignored", None
    repository = db.scalar(select(Repository).where(
        Repository.installation_id == installation.id, Repository.github_id == payload["repository"]["id"], Repository.active))
    if repository is None:
        return "ignored", None
    repository.full_name = payload["repository"]["full_name"]  # follow renames
    sender = (payload.get("sender") or {}).get("login", "github")
    pr, analysis = record_event(db, repository, payload, action, f"github:{sender}")
    if analysis is None:
        return "unchanged", None
    audit(db, pr.org_id, f"github:{sender}", "analysis.requested", pull_request=pr.number, sha=pr.head_sha, trigger=action)
    return "queued", analysis.id
