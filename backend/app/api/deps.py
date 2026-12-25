from __future__ import annotations

from typing import Annotated

from fastapi import Cookie, Depends, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.app.core.db import get_db
from backend.app.core.security import SESSION_COOKIE, password_mark, unsign
from backend.app.models import Analysis, AuditEvent, PullRequest, Repository, RepositoryGrant, User

Db = Annotated[Session, Depends(get_db)]


def current_user(db: Db, token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None) -> User:
    claims = unsign("session", token) if token else None
    user = db.get(User, claims["uid"]) if claims else None
    if user is None or claims.get("pw") != password_mark(user.password_hash):
        raise HTTPException(401, "Sign in to continue")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def require(*roles: str):
    def check(user: CurrentUser) -> User:
        if user.role not in roles:
            raise HTTPException(403, f"This action needs one of these roles: {', '.join(roles)}")
        return user

    return check


Admin = Annotated[User, Depends(require("admin"))]


def visible_repositories(user: User):
    """The one place that decides which repositories a user can see. Returns a select of ids."""
    query = select(Repository.id).where(Repository.org_id == user.org_id)
    if user.role != "admin":
        granted = select(RepositoryGrant.repository_id).where(RepositoryGrant.user_id == user.id)
        query = query.where(or_(Repository.restricted.is_(False), Repository.id.in_(granted)))
    return query


# Objects outside the caller's scope return 404, so their existence is not revealed.


def repository_or_404(db: Session, user: User, repository_id: int) -> Repository:
    found = db.scalar(select(Repository).where(Repository.id == repository_id, Repository.id.in_(visible_repositories(user))))
    if found is None:
        raise HTTPException(404, "Repository not found")
    return found


def pull_request_or_404(db: Session, user: User, pull_request_id: int) -> PullRequest:
    found = db.scalar(select(PullRequest).where(
        PullRequest.id == pull_request_id, PullRequest.repository_id.in_(visible_repositories(user))))
    if found is None:
        raise HTTPException(404, "Pull request not found")
    return found


def analysis_or_404(db: Session, user: User, analysis_id: int) -> Analysis:
    found = db.scalar(select(Analysis).join(PullRequest).where(
        Analysis.id == analysis_id, PullRequest.repository_id.in_(visible_repositories(user))))
    if found is None:
        raise HTTPException(404, "Analysis not found")
    return found


def audit(db: Session, org_id: int, actor: str, action: str, **detail) -> None:
    db.add(AuditEvent(org_id=org_id, actor=actor, action=action, detail=detail))
