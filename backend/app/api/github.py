"""Connect a GitHub App installation to an organization."""

from __future__ import annotations

import json
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.api.deps import Admin, CurrentUser, Db, audit
from backend.app.core.config import get_settings
from backend.app.core.security import sign, unsign
from backend.app.integrations.github import GitHubClient, GitHubError, installation_for_user
from backend.app.integrations.github_app import NAME, AppError, from_manifest, github_app, manifest, save, verify
from backend.app.models import Installation, Organization, ServerSecret, User
from backend.app.schemas.api import GitHubAppIn
from backend.app.services.incidents import embedder
from backend.app.services.repositories import upsert_repositories
from backend.app.services.risk import active_scorer

router = APIRouter(prefix="/api", tags=["github"])


def owns_server(db: Session, user: User) -> bool:
    """The GitHub App serves every company, so on a live server only the first company's admins may change it."""
    if user.role != "admin":
        return False
    return get_settings().environment == "development" or user.org_id == db.scalar(select(func.min(Organization.id)))


def _owner(user: Admin, db: Db) -> User:
    if not owns_server(db, user):
        raise HTTPException(403, "Only the person who runs this server can change its GitHub details")
    if (app := github_app()) and app.source == "environment":
        raise HTTPException(409, "The GitHub details are set in the server's environment. Change them there.")
    return user


Owner = Annotated[User, Depends(_owner)]


def _webhook_base() -> str:
    return (get_settings().render_external_url or get_settings().public_url).rstrip("/")


@router.post("/github/app/manifest")
def start_app(user: Owner) -> dict:
    """A form for the browser to send to GitHub, where the owner confirms creating the App."""
    state = sign("github-app", {"uid": user.id}, 3600)
    return {"action": f"https://github.com/settings/apps/new?state={state}",
            "manifest": json.dumps(manifest(user.organization.name, _webhook_base()))}


@router.get("/github/app/created")
def app_created(user: Owner, db: Db, state: str = "", code: str = "") -> RedirectResponse:
    settings_page = f"{get_settings().public_url}/settings"
    claims = unsign("github-app", state)
    if claims is None or claims["uid"] != user.id:
        return RedirectResponse(f"{settings_page}?error={quote('The setup took too long. Start again from this page.')}")
    try:
        app = from_manifest(code)
    except AppError as exc:
        return RedirectResponse(f"{settings_page}?error={quote(str(exc))}")
    _store(db, user, app)
    return RedirectResponse(f"{settings_page}?app=ready")


@router.put("/github/app", status_code=204)
def enter_app(body: GitHubAppIn, user: Owner, db: Db) -> None:
    """Save the details of an App that already exists. The saved secrets are never sent back."""
    try:
        app = verify(body.app_id.strip(), body.client_secret.strip(), body.private_key, body.webhook_secret.strip())
    except AppError as exc:
        raise HTTPException(422, str(exc)) from exc
    _store(db, user, app)


@router.delete("/github/app", status_code=204)
def remove_app(user: Owner, db: Db) -> None:
    if row := db.get(ServerSecret, NAME):
        db.delete(row)
        audit(db, user.org_id, user.email, "github_app.removed")
        db.commit()
    GitHubClient._tokens.clear()


def _store(db: Session, user: User, app) -> None:
    save(db, app)
    audit(db, user.org_id, user.email, "github_app.saved", app=app.slug)
    db.commit()
    GitHubClient._tokens.clear()  # they belong to the App used before


@router.get("/settings")
def settings_status(user: CurrentUser, db: Db) -> dict:
    s, app = get_settings(), github_app()
    installations = db.scalars(select(Installation).where(Installation.org_id == user.org_id))
    return {
        "github_configured": app is not None and app.complete,
        "github_app": {
            "slug": app.slug if app else None, "source": app.source if app else None, "can_manage": owns_server(db, user),
            "webhook_url": f"{_webhook_base()}/webhooks/github",
        },
        "installations": [{"id": i.id, "account": i.account, "created_at": i.created_at} for i in installations],
        "risk_scorer": active_scorer(),
        "llm": f"{s.llm_provider}:{s.llm_model}" if s.llm_provider else None,
        "embedder": embedder().name,
        "graph_backend": s.graph_backend,
        "task_backend": s.task_backend,
    }


@router.get("/github/install")
def install(user: Admin) -> RedirectResponse:
    app = github_app()
    if app is None or not app.complete:
        raise HTTPException(409, "The GitHub App is not configured on this server")
    state = sign("github-install", {"uid": user.id}, 900)
    return RedirectResponse(f"https://github.com/apps/{app.slug}/installations/new?state={state}")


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
