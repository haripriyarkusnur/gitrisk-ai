from __future__ import annotations

from functools import lru_cache

import numpy as np
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ai_engine.embeddings import HashingEmbedder, OpenAIEmbedder
from backend.app.core.config import get_settings
from backend.app.models import Incident, Repository

MIN_SIMILARITY = 0.12


@lru_cache
def embedder():
    s = get_settings()
    if s.embedding_provider == "openai":
        if not s.embedding_api_key or not s.embedding_model:
            raise ValueError("EMBEDDING_API_KEY and EMBEDDING_MODEL are required for OpenAI embeddings")
        return OpenAIEmbedder(s.embedding_api_key, s.embedding_model)
    return HashingEmbedder()


def add_incident(db: Session, org_id: int, **fields) -> Incident:
    text = " ".join(
        str(fields.get(k) or "") for k in ("title", "description", "root_cause", "component", "incident_type")
    )
    model = embedder()
    incident = Incident(org_id=org_id, embedder=model.name, embedding=model.embed(text), **fields)
    db.add(incident)
    db.flush()
    return incident


def similar_incidents(
    db: Session, org_id: int, text: str, repository: Repository | None = None, *, language: str | None = None,
    component: str | None = None, incident_type: str | None = None, limit: int = 5,
) -> list[dict]:
    model = embedder()
    vector = model.embed(text)
    query = select(Incident).where(Incident.org_id == org_id, Incident.embedder == model.name)
    if repository is not None:
        # A report must not reveal another repository that has restricted access, and simulated
        # incidents must never appear as evidence for a real repository.
        hidden = select(Repository.id).where(
            Repository.org_id == org_id, Repository.restricted, Repository.id != repository.id)
        query = query.where(
            or_(Incident.repository_id.is_(None), Incident.repository_id.not_in(hidden)),
            Incident.is_synthetic == repository.is_demo,
        )
    if language:
        query = query.where(or_(Incident.language == language, Incident.language.is_(None)))
    if component:
        query = query.where(Incident.component == component)
    if incident_type:
        query = query.where(Incident.incident_type == incident_type)

    if db.get_bind().dialect.name == "postgresql":
        distance = Incident.embedding.cosine_distance(vector)
        rows = [(i, 1 - float(d)) for i, d in db.execute(query.add_columns(distance).order_by(distance).limit(limit))]
    else:
        incidents = db.scalars(query).all()
        if not incidents:
            return []
        matrix, target = np.array([i.embedding for i in incidents]), np.array(vector)
        norms = np.linalg.norm(matrix, axis=1) * np.linalg.norm(target)
        scores = matrix @ target / np.where(norms == 0, 1, norms)
        rows = sorted(zip(incidents, scores.tolist(), strict=True), key=lambda r: -r[1])[:limit]
    return [{**incident_dict(i), "similarity": round(s, 3)} for i, s in rows if s >= MIN_SIMILARITY]


def incident_dict(i: Incident) -> dict:
    fields = (
        "id", "title", "description", "component", "incident_type", "severity", "language", "root_cause", "resolution",
        "commit_sha", "related_pull_requests", "source_url", "occurred_at", "is_synthetic", "repository_id", "deployment_id",
    )
    return {"incident_id": i.key, **{f: getattr(i, f) for f in fields}}
