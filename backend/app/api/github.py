"""Connect a GitHub App installation to an organization."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from backend.app.api.deps import Admin, CurrentUser, Db, audit
from backend.app.core.config import get_settings
from backend.app.core.security import sign, unsign
from backend.app.integrations.github import GitHubClient, GitHubError, installation_for_user
from backend.app.models import Installation
from backend.app.services.incidents import embedder
from backend.app.services.repositories import upsert_repositories

router = APIRouter(prefix="/api", tags=["github"])


@router.get("/settings")
def settings_status(user: CurrentUser, db: Db) -> dict:
    s = get_settings()
    installations = db.scalars(select(Installation).where(Installation.org_id == user.org_id))
    return {
        "github_configured": s.github_configured and bool(s.github_client_id and s.github_client_secret and s.github_app_slug),
        "installations": [{"id": i.id, "account": i.account, "created_at": i.created_at} for i in installations],
        "risk_scorer": s.risk_scorer,
        "llm": f"{s.llm_provider}:{s.llm_model}" if s.llm_provider else None,
        "embedder": embedder().name,
        "graph_backend": s.graph_backend,
        "task_backend": s.task_backend,
    }


@router.get("/github/install")
def install(user: Admin) -> RedirectResponse:
    s = get_settings()
    if not s.github_app_slug:
        raise HTTPException(409, "The GitHub App is not configured on this server")
    state = sign("github-install", {"uid": user.id}, 900)
    return RedirectResponse(f"https://github.com/apps/{s.github_app_slug}/installations/new?state={state}")


@router.get("/github/callback")
def callback(user: Admin, db: Db, state: str = "", code: str = "", installation_id: int = 0) -> RedirectResponse:
    def back(error: str = "") -> RedirectResponse:
        return RedirectResponse(f"{get_settings().public_url}/settings" + (f"?error={quote(error)}" if error else "?connected=1"))

    claims = unsign("github-install", state)
    if claims is None or claims["uid"] != user.id:
        return back("The install link expired. Start again from this page.")
    if not code or not installation_id:
        return back("GitHub did not confirm the installation. An organization owner may need to approve it.")
    try:
        details = installation_for_user(code, installation_id)
        if details is None:
            return back("Your GitHub account cannot access that installation.")
        installation = db.get(Installation, installation_id)
        if installation is not None and installation.org_id != user.org_id:
            return back("That installation is already connected to another organization.")
        if installation is None:
            installation = Installation(id=installation_id, org_id=user.org_id, account=details["account"]["login"])
            db.add(installation)
        client = GitHubClient(installation_id)
        try:
            count = upsert_repositories(db, installation, client.repositories())
        finally:
            client.close()
    except GitHubError as exc:
        db.rollback()
        return back(str(exc))
    audit(db, user.org_id, user.email, "installation.connected", installation_id=installation_id, repositories=count)
    db.commit()
    return back()
