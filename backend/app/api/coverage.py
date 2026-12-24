from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.app.api.deps import Admin, Db, audit, repository_or_404
from backend.app.core.db import new_session
from backend.app.models import Repository
from backend.app.services import coverage
from backend.app.workers.queue import enqueue

router = APIRouter(prefix="/api", tags=["coverage"])
MAX_BODY = 20 * 1024 * 1024


@router.post("/repositories/{repository_id}/coverage-token")
def create_token(repository_id: int, user: Admin, db: Db) -> dict:
    """Create the token CI uses to upload coverage. It replaces any earlier one and is shown only once."""
    repository = repository_or_404(db, user, repository_id)
    token, repository.coverage_token_hash = coverage.new_token()
    audit(db, user.org_id, user.email, "coverage_token.created", repository=repository.full_name)
    db.commit()
    return {"token": token}


@router.post("/coverage", status_code=202)
async def upload(
    request: Request, commit: Annotated[str, Query(pattern=r"^[0-9a-f]{40}$")], authorization: Annotated[str, Header()] = "",
) -> dict:
    """Upload an LCOV report as the request body, with `Authorization: Bearer <coverage token>`."""
    repository_id = await run_in_threadpool(_authorize, authorization)
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            raise HTTPException(413, "The report is larger than 20 MB")
    try:
        files = await run_in_threadpool(coverage.parse_lcov, body.decode("utf-8", "replace"))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    jobs = await run_in_threadpool(_store, repository_id, commit, files)
    return {"files": len(files), "analyses_started": len(jobs)}


def _authorize(header: str) -> int:
    scheme, _, token = header.partition(" ")
    if scheme.lower() == "bearer" and token:
        with new_session() as db:
            found = db.scalar(select(Repository.id).where(
                Repository.coverage_token_hash == coverage.token_hash(token.strip()), Repository.active))
        if found is not None:
            return found
    raise HTTPException(401, "Invalid coverage token")


def _store(repository_id: int, commit: str, files: dict) -> list[int]:
    for _ in range(3):  # two uploads for one commit can race to create the row; the loser merges into it
        with new_session() as db:
            try:
                jobs = coverage.store(db, db.get(Repository, repository_id), commit, files)
                db.commit()
            except IntegrityError:
                db.rollback()
                continue
        for job in jobs:
            enqueue(job)
        return jobs
    raise HTTPException(503, "Conflicting uploads; try again")
