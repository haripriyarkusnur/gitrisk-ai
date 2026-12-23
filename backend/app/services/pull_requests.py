"""Record pull request events and create the analysis each commit needs."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models import Analysis, PullRequest, Repository


def record_event(db: Session, repository: Repository, payload: dict, action: str, sender: str) -> tuple[PullRequest, Analysis | None]:
    data = payload["pull_request"]
    updated = datetime.fromisoformat(data["updated_at"].replace("Z", "+00:00"))
    pr = db.scalar(select(PullRequest).where(
        PullRequest.repository_id == repository.id, PullRequest.number == data["number"]).with_for_update(of=PullRequest))
    if pr is not None and updated < pr.github_updated_at:
        return pr, None  # GitHub does not guarantee order; an older event must not move the head back
    if pr is None:
        pr = PullRequest(org_id=repository.org_id, repository_id=repository.id, number=data["number"])
        db.add(pr)
    pr.title, pr.body = data["title"], data.get("body") or ""
    pr.author, pr.url = (data.get("user") or {}).get("login", "unknown"), data.get("html_url")
    pr.branch, pr.head_sha = data["head"]["ref"], data["head"]["sha"]
    pr.base_branch, pr.base_sha = data["base"]["ref"], data["base"]["sha"]
    pr.github_updated_at = updated
    db.flush()
    if action == "edited":
        # Only a new base branch changes the diff of an unchanged commit.
        return pr, new_analysis(db, pr, "base_changed", sender, rerun=True) if "base" in payload.get("changes", {}) else None
    return pr, new_analysis(db, pr, action, sender)


def new_analysis(db: Session, pr: PullRequest, trigger: str, actor: str, rerun: bool = False) -> Analysis | None:
    last = db.scalar(select(func.max(Analysis.run)).where(
        Analysis.pull_request_id == pr.id, Analysis.head_sha == pr.head_sha))
    if last is not None and not rerun:
        return None  # this commit already has an analysis
    analysis = Analysis(
        org_id=pr.org_id, pull_request_id=pr.id, head_sha=pr.head_sha, base_sha=pr.base_sha,
        run=0 if last is None else last + 1, trigger=trigger, triggered_by=actor, status="queued",
    )
    db.add(analysis)
    db.flush()
    return analysis
