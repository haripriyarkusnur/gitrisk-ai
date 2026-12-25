from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Installation, Repository


def upsert_repositories(db: Session, installation: Installation, items: list[dict]) -> int:
    known = {r.github_id: r for r in db.scalars(select(Repository).where(Repository.org_id == installation.org_id))}
    linked = {r.full_name: r for r in db.scalars(select(Repository).where(
        Repository.org_id == installation.org_id, Repository.is_public_link))}
    for item in items:
        repository = known.get(item["id"])
        if repository is None and (repository := linked.get(item["full_name"])):
            repository.github_id = item["id"]  # added by link before; keep its history
        if repository is None:
            repository = Repository(org_id=installation.org_id, github_id=item["id"], full_name=item["full_name"])
            db.add(repository)
        repository.full_name, repository.installation_id, repository.active = item["full_name"], installation.id, True
    return len(items)
