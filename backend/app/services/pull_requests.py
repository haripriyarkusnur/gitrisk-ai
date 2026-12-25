"""Record pull request events and create the analysis each commit needs."""

from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.integrations.github import LATEST, GitHubClient, GitHubError
from backend.app.models import Analysis, Installation, PullRequest, Repository
from backend.app.services.repositories import upsert_repositories

LINK = re.compile(
    r"(?:https?://)?(?:www\.)?github\.com/([\w-]+/[\w.-]+)"
    r"(?:/pull/([1-9]\d{0,8})(?:[/?#].*)?|/?(?:[?#].*)?)",
    re.ASCII | re.IGNORECASE)


def parse_link(text: str) -> tuple[str, int] | None:
    """('owner/name', number) from the address of a GitHub pull request. A project address gives LATEST as the number."""
    found = LINK.fullmatch(text.strip())
    if found is None:
        return None
    repo = found[1] if found[2] else found[1].removesuffix(".git")
    return (repo, int(found[2] or LATEST)) if repo.partition("/")[2] not in {"", ".", ".."} else None


def fetch(repo: str, number: int, installation_id: int | None) -> dict:
    """The pull request as GitHub has it now. Without an installation, only public ones can be read."""
    client = GitHubClient(installation_id)
    try:
        return client.latest_commit(repo) if number == LATEST else client.pull_request(repo, number)
    finally:
        client.close()


def connected_repository(db: Session, org_id: int, full_name: str) -> Repository | None:
    """The repository with this name that the company reaches through the GitHub App."""
    return db.scalar(select(Repository).where(
        Repository.org_id == org_id, func.lower(Repository.full_name) == full_name.lower(), Repository.active,
        Repository.installation_id.is_not(None)))


def refresh_connected(db: Session, org_id: int) -> None:
    """Ask GitHub which repositories the company has allowed, for servers that its notifications do not reach."""
    for installation in db.scalars(select(Installation).where(Installation.org_id == org_id)).all():
        client = GitHubClient(installation.id)
        try:
            upsert_repositories(db, installation, client.repositories())
            db.commit()
        except GitHubError:
            db.rollback()  # the caller reports that the repository was not found
        finally:
            client.close()


def public_repository(db: Session, org_id: int, full_name: str) -> Repository:
    """A row for a public repository that is read without the GitHub App. Webhooks never match it."""
    repository = db.scalar(select(Repository).where(
        Repository.org_id == org_id, Repository.full_name == full_name, Repository.is_public_link))
    if repository is None:
        repository = Repository(org_id=org_id, full_name=full_name, active=False)
        db.add(repository)
        db.flush()
    return repository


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
