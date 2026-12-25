"""Incidents, deployments, model metadata and the audit log."""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select

from backend.app.api.deps import Admin, CurrentUser, Db, audit, repository_or_404, require, visible_repositories
from backend.app.models import Analysis, AuditEvent, Deployment, Incident, PullRequest, User, now
from backend.app.schemas.api import DeploymentIn, IncidentIn
from backend.app.services.incidents import add_incident, incident_dict, similar_incidents
from backend.app.services.risk import active_scorer, is_regression
from ml.drift import drift
from ml.heuristic import RULES
from ml.registry import all_metadata, serving_model

router = APIRouter(prefix="/api", tags=["records"])
Recorder = Annotated[User, Depends(require("admin", "devops", "tech_lead"))]


@router.get("/incidents")
def incidents(
    user: CurrentUser, db: Db, q: Annotated[str, Query(max_length=500)] = "", component: str | None = None,
    incident_type: str | None = None, language: str | None = None,
) -> list[dict]:
    visible = set(db.scalars(visible_repositories(user)))
    if q.strip():
        found = similar_incidents(
            db, user.org_id, q, component=component, incident_type=incident_type, language=language, limit=50)
        return [i for i in found if i["repository_id"] is None or i["repository_id"] in visible]
    query = select(Incident).where(
        Incident.org_id == user.org_id, or_(Incident.repository_id.is_(None), Incident.repository_id.in_(visible)))
    for column, value in ((Incident.component, component), (Incident.incident_type, incident_type), (Incident.language, language)):
        if value:
            query = query.where(column == value)
    return [incident_dict(i) for i in db.scalars(query.order_by(Incident.occurred_at.desc()).limit(200))]


@router.post("/incidents", status_code=201)
def create_incident(body: IncidentIn, user: Recorder, db: Db) -> dict:
    if body.repository_id is not None:
        repository_or_404(db, user, body.repository_id)
    if db.scalar(select(Incident.id).where(Incident.org_id == user.org_id, Incident.key == body.key)):
        raise HTTPException(409, f"Incident {body.key} already exists")
    if body.deployment_id is not None:
        deployment = db.scalar(select(Deployment).where(
            Deployment.id == body.deployment_id, Deployment.repository_id.in_(visible_repositories(user))))
        if deployment is None:
            raise HTTPException(404, "Deployment not found")
        if body.occurred_at < deployment.deployed_at:
            raise HTTPException(422, "The incident started before that deployment")
        deployment.regressed_at = min(filter(None, (deployment.regressed_at, body.occurred_at)))
    fields = body.model_dump()
    fields["source_url"] = str(body.source_url) if body.source_url else None
    incident = add_incident(db, user.org_id, **fields)
    audit(db, user.org_id, user.email, "incident.created", key=body.key)
    db.commit()
    return incident_dict(incident)


@router.post("/deployments", status_code=201)
def create_deployment(body: DeploymentIn, user: Recorder, db: Db) -> dict:
    repository = repository_or_404(db, user, body.repository_id)
    pr, components = None, body.components
    if body.pull_request_number is not None:
        pr = db.scalar(select(PullRequest).where(
            PullRequest.repository_id == repository.id, PullRequest.number == body.pull_request_number))
        if pr is None:
            raise HTTPException(404, "Pull request not found")
        if not components:
            changes = db.scalar(select(Analysis.changes).where(
                Analysis.pull_request_id == pr.id, Analysis.changes.is_not(None)).order_by(Analysis.id.desc()).limit(1))
            files = [f["path"] for f in (changes or {}).get("files", []) if f["analyzed"] and not f["is_test"]]
            components = sorted({f.rpartition(".")[0] for f in files})
    deployment = Deployment(
        org_id=user.org_id, repository_id=repository.id, pull_request_id=pr.id if pr else None, commit_sha=body.commit_sha,
        components=components, deployed_at=body.deployed_at)
    db.add(deployment)
    db.flush()
    audit(db, user.org_id, user.email, "deployment.recorded", deployment_id=deployment.id, sha=body.commit_sha)
    db.commit()
    return {"id": deployment.id, "components": components}


@router.get("/models")
def models(user: CurrentUser, db: Db) -> dict:
    """Only models trained on real outcomes are listed. Until there is one, the page explains the fixed rules."""
    active = serving_model()
    rows = db.scalars(select(Analysis.features).where(
        Analysis.org_id == user.org_id, Analysis.features.is_not(None), Analysis.created_at >= now() - timedelta(days=30),
    ).order_by(Analysis.id.desc()).limit(2000)).all() if active else []
    real = db.scalars(select(Deployment).where(Deployment.org_id == user.org_id, Deployment.is_synthetic.is_(False))).all()
    return {
        "scorer": active_scorer(),
        "active_version": active.metadata["version"] if active else None,
        "drift": drift(active.metadata, rows) if active else None,
        "versions": [m for m in all_metadata() if not m["is_synthetic"]],
        "rules": [{"label": label, "weight": weight} for weight, _, label in RULES.values()],
        "recorded": {"deployments": len(real), "failures": sum(is_regression(d) for d in real)},
    }


@router.get("/audit")
def audit_log(user: Admin, db: Db) -> list[dict]:
    rows = db.scalars(select(AuditEvent).where(AuditEvent.org_id == user.org_id).order_by(AuditEvent.id.desc()).limit(100))
    return [{f: getattr(e, f) for f in ("id", "actor", "action", "detail", "created_at")} for e in rows]
