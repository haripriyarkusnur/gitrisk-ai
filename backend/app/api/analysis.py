from __future__ import annotations

from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import Integer, and_, cast, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from backend.app.api.deps import (
    Admin,
    CurrentUser,
    Db,
    analysis_or_404,
    audit,
    pull_request_or_404,
    repository_or_404,
    visible_repositories,
)
from backend.app.integrations.github import LATEST, GitHubError
from backend.app.integrations.graph_store import graph_store
from backend.app.models import Analysis, PullRequest, Repository, RepositoryGrant, User, now
from backend.app.schemas.api import PullRequestLinkIn, RepositoryIn
from backend.app.services.pull_requests import (
    connected_repository,
    fetch,
    new_analysis,
    parse_link,
    public_repository,
    record_event,
    refresh_connected,
)
from backend.app.workers.queue import enqueue

router = APIRouter(prefix="/api", tags=["analysis"])


def latest_ids():
    """Newest analysis of each pull request's current head commit; older commits never count as current."""
    return (
        select(func.max(Analysis.id)).join(PullRequest, PullRequest.id == Analysis.pull_request_id)
        .where(Analysis.head_sha == PullRequest.head_sha).group_by(Analysis.pull_request_id)
    )


def analysis_summary(a: Analysis | None, pr: PullRequest) -> dict | None:
    if a is None:
        return None
    return {
        "id": a.id, "head_sha": a.head_sha, "run": a.run, "status": a.status, "stage": a.stage, "is_current": a.head_sha == pr.head_sha,
        "risk_level": a.risk_level, "risk_score": a.risk_score, "scorer_version": a.scorer_version, "trigger": a.trigger,
        "triggered_by": a.triggered_by, "attempts": a.attempts, "error": a.error, "created_at": a.created_at,
        "completed_at": a.completed_at,
        "duration_seconds": round((a.completed_at - a.started_at).total_seconds(), 1) if a.completed_at and a.started_at else None,
    }


def pull_request_dict(pr: PullRequest, a: Analysis | None) -> dict:
    return {
        "id": pr.id, "number": pr.number, "title": pr.title, "author": pr.author, "branch": pr.branch,
        "base_branch": pr.base_branch, "head_sha": pr.head_sha, "url": pr.url, "updated_at": pr.github_updated_at,
        "repository": {"id": pr.repository.id, "full_name": pr.repository.full_name, "is_demo": pr.repository.is_demo},
        "analysis": analysis_summary(a, pr),
    }


@router.get("/overview")
def overview(user: CurrentUser, db: Db, days: Annotated[int, Query(ge=7, le=90)] = 30) -> dict:
    repos, since = visible_repositories(user), now() - timedelta(days=days)
    rows = db.execute(
        select(Analysis.risk_level, Analysis.status, Analysis.created_at).join(PullRequest)
        .where(Analysis.id.in_(latest_ids()), PullRequest.repository_id.in_(repos), Analysis.created_at >= since)
    ).all()
    levels = {"LOW": 0, "MEDIUM": 0, "HIGH": 0}
    trend = {(since + timedelta(days=i)).date().isoformat(): dict(levels) for i in range(1, days + 1)}
    for level, _, created in rows:
        if level:
            levels[level] += 1
            if (day := created.date().isoformat()) in trend:
                trend[day][level] += 1
    statuses: dict[str, int] = {}
    for _, status, _ in rows:
        statuses[status] = statuses.get(status, 0) + 1
    risky = db.execute(
        select(PullRequest, Analysis).join(Analysis, Analysis.pull_request_id == PullRequest.id)
        .where(Analysis.id.in_(latest_ids()), PullRequest.repository_id.in_(repos), Analysis.risk_level == "HIGH")
        .order_by(Analysis.risk_score.desc(), Analysis.id.desc()).limit(5)
    ).all()
    return {
        "days": days, "analyzed": sum(levels.values()), "levels": levels, "statuses": statuses,
        "trend": [{"date": d, **v} for d, v in trend.items()],
        "high_risk": [pull_request_dict(pr, a) for pr, a in risky],
    }


@router.get("/repositories")
def repositories(user: CurrentUser, db: Db) -> list[dict]:
    rows = db.scalars(select(Repository).where(Repository.id.in_(visible_repositories(user))).order_by(Repository.full_name)).all()
    grants: dict[int, list[int]] = {}
    if user.role == "admin":
        for g in db.scalars(select(RepositoryGrant).where(RepositoryGrant.repository_id.in_([r.id for r in rows]))):
            grants.setdefault(g.repository_id, []).append(g.user_id)
    fields = ("id", "full_name", "active", "restricted", "is_demo", "critical_paths", "post_comment", "is_public_link")
    return [{**{f: getattr(r, f) for f in fields}, "granted_user_ids": grants.get(r.id, [])} for r in rows]


@router.patch("/repositories/{repository_id}", status_code=204)
def update_repository(repository_id: int, body: RepositoryIn, user: Admin, db: Db) -> None:
    repository = repository_or_404(db, user, repository_id)
    changes = body.model_dump(exclude_none=True)
    granted = changes.pop("granted_user_ids", None)
    for field, value in changes.items():
        setattr(repository, field, value)
    if granted is not None:
        valid = db.scalars(select(User.id).where(User.org_id == user.org_id, User.id.in_(granted))).all()
        db.query(RepositoryGrant).filter_by(repository_id=repository.id).delete()
        db.add_all(RepositoryGrant(repository_id=repository.id, user_id=u) for u in valid)
    audit(db, user.org_id, user.email, "repository.updated", repository=repository.full_name, **body.model_dump(exclude_none=True))
    db.commit()


@router.get("/repositories/{repository_id}/graph")
def graph(
    repository_id: int, user: CurrentUser, db: Db, focus: str | None = None, search: str = "",
    sha: str | None = None, depth: Annotated[int, Query(ge=1, le=5)] = 2,
) -> dict:
    """Without `focus`, returns nodes matching `search`. With it, the focus node's neighbourhood."""
    repository = repository_or_404(db, user, repository_id)
    sha = sha or db.scalar(
        select(Analysis.head_sha).join(PullRequest)
        .where(PullRequest.repository_id == repository.id, Analysis.report.is_not(None)).order_by(Analysis.id.desc()).limit(1))
    if sha is None:
        return {"commit_sha": None, "nodes": [], "edges": []}
    store, scope = graph_store(), (user.org_id, repository.id, sha)
    if focus is None:
        return {"commit_sha": sha, "nodes": store.search(*scope, search), "edges": []}
    return {"commit_sha": sha, **store.neighbourhood(*scope, focus, depth)}


@router.get("/pull-requests")
def list_pull_requests(
    user: CurrentUser, db: Db, q: Annotated[str, Query(max_length=200)] = "",
    risk: Literal["LOW", "MEDIUM", "HIGH"] | None = None, repository_id: int | None = None,
    page: Annotated[int, Query(ge=1)] = 1, size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> dict:
    latest = aliased(Analysis)
    query = (
        select(PullRequest, latest)
        .outerjoin(latest, and_(latest.pull_request_id == PullRequest.id, latest.id.in_(latest_ids())))
        .where(PullRequest.repository_id.in_(visible_repositories(user)))
    )
    if q := q.strip():
        number = q.removeprefix("#")
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        matches = [PullRequest.title.ilike(f"%{escaped}%", escape="\\")]
        if number.isdecimal() and len(number) < 10:
            matches.append(PullRequest.number == cast(int(number), Integer))
        query = query.where(or_(*matches))
    if risk:
        query = query.where(latest.risk_level == risk)
    if repository_id:
        query = query.where(PullRequest.repository_id == repository_id)
    total = db.scalar(select(func.count()).select_from(query.with_only_columns(PullRequest.id).order_by(None).subquery()))
    rows = db.execute(query.order_by(PullRequest.github_updated_at.desc(), PullRequest.id.desc()).limit(size).offset((page - 1) * size))
    return {"total": total, "page": page, "size": size, "items": [pull_request_dict(pr, a) for pr, a in rows.unique()]}


@router.get("/pull-requests/{pull_request_id}")
def pull_request(pull_request_id: int, user: CurrentUser, db: Db) -> dict:
    pr = pull_request_or_404(db, user, pull_request_id)
    history = db.scalars(select(Analysis).where(Analysis.pull_request_id == pr.id).order_by(Analysis.id.desc())).unique().all()
    current = next((a for a in history if a.head_sha == pr.head_sha), None)
    return {**pull_request_dict(pr, current), "body": pr.body, "history": [analysis_summary(a, pr) for a in history]}


def _fetch(repo: str, number: int, installation_id: int | None) -> dict:
    try:
        return fetch(repo, number, installation_id)
    except GitHubError as exc:
        if exc.retryable:
            minutes = max(1, round((exc.retry_after or 60) / 60))
            raise HTTPException(503, f"GitHub is not answering or its hourly limit is used up. Try again in about {minutes} min.") from exc
        raise HTTPException(
            404, "GitHub did not show us anything at that address. The project is private, or the link has a typing mistake.") from exc


@router.post("/pull-requests", status_code=202)
def add_pull_request(body: PullRequestLinkIn, user: CurrentUser, db: Db) -> dict:
    """Analyze a pasted pull request, or the latest code change of a pasted project. 

    Public ones need no GitHub App, and nothing is posted to them.
    """
    link = parse_link(body.url)
    if link is None:
        raise HTTPException(422, "Paste the address of a GitHub project or pull request, such as https://github.com/owner/project")
    repo, number = link
    connected = connected_repository(db, user.org_id, repo)
    if connected is not None:
        repository_or_404(db, user, connected.id)
    try:
        data = _fetch(repo, number, connected.installation_id if connected else None)
    except HTTPException as exc:
        if connected is not None or exc.status_code != 404:
            raise
        refresh_connected(db, user.org_id)  # access may have been given on GitHub a moment ago
        connected = connected_repository(db, user.org_id, repo)
        if connected is None:
            raise
        repository_or_404(db, user, connected.id)
        data = _fetch(repo, number, connected.installation_id)
    repository = connected or public_repository(db, user.org_id, data["base"]["repo"]["full_name"])
    repository_or_404(db, user, repository.id)
    try:
        pr, analysis = record_event(db, repository, {"pull_request": data}, "manual", user.email)
        if analysis is not None:
            audit(db, user.org_id, user.email, "analysis.requested", pull_request=number, repository=repository.full_name, trigger="link")
        db.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "Someone else just added this pull request") from exc
    if analysis is not None:
        enqueue(analysis.id)
    return {"pull_request_id": pr.id, "status": "queued" if analysis else "already_analyzed"}


@router.post("/pull-requests/{pull_request_id}/analyses", status_code=202)
def reanalyze(pull_request_id: int, user: CurrentUser, db: Db) -> dict:
    pr = pull_request_or_404(db, user, pull_request_id)
    if not pr.repository.active and not pr.repository.is_public_link:
        raise HTTPException(409, "This repository is no longer connected to GitHub")
    busy = db.scalar(select(Analysis.id).where(
        Analysis.pull_request_id == pr.id, Analysis.head_sha == pr.head_sha,
        Analysis.status.in_(["queued", "running", "retrying"])))
    if busy:
        return {"analysis_id": busy, "status": "already_running"}
    if pr.repository.is_public_link or pr.number == LATEST:  # no webhooks, so look for newer commits now
        data = _fetch(pr.repository.full_name, pr.number, pr.repository.installation_id)
        pr, analysis = record_event(db, pr.repository, {"pull_request": data}, "manual", user.email)
        if analysis is not None:
            db.commit()
            enqueue(analysis.id)
            return {"analysis_id": analysis.id, "status": "queued"}
    try:
        analysis = new_analysis(db, pr, "manual", user.email, rerun=True)
        audit(db, pr.org_id, user.email, "analysis.requested", pull_request=pr.number, sha=pr.head_sha, trigger="manual")
        db.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "Another analysis of this commit just started") from exc
    enqueue(analysis.id)
    return {"analysis_id": analysis.id, "status": "queued"}


@router.get("/analyses/compare")
def compare(previous: int, latest: int, user: CurrentUser, db: Db) -> dict:
    a, b = analysis_or_404(db, user, previous), analysis_or_404(db, user, latest)
    if a.pull_request_id != b.pull_request_id:
        raise HTTPException(400, "Both analyses must belong to the same pull request")
    if a.report is None or b.report is None:
        raise HTTPException(409, "Both analyses must be complete")

    def diff(before: list[str], after: list[str]) -> dict:
        return {"added": sorted(set(after) - set(before)), "removed": sorted(set(before) - set(after))}

    def tests(x: Analysis) -> list[str]:
        return [t["title"] for t in x.report["recommended_tests"]]

    return {
        "previous": analysis_summary(a, a.pull_request), "latest": analysis_summary(b, b.pull_request),
        "score_change": round(b.risk_score - a.risk_score, 4) if a.scorer_version == b.scorer_version else None,
        "components": diff(a.report["impacted_components"], b.report["impacted_components"]),
        "symbols": diff([s["id"] for s in a.changes["symbols"]], [s["id"] for s in b.changes["symbols"]]),
        "tests": diff(tests(a), tests(b)),
        "features": {k: [a.features.get(k), v] for k, v in b.features.items() if a.features.get(k) != v},
    }


@router.get("/analyses/{analysis_id}")
def analysis(analysis_id: int, user: CurrentUser, db: Db) -> dict:
    a = analysis_or_404(db, user, analysis_id)
    return {**analysis_summary(a, a.pull_request), "pull_request_id": a.pull_request_id,
            "changes": a.changes, "impact": a.impact, "risk": a.risk, "report": a.report}
