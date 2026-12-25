"""The server's own GitHub App: from environment variables, or entered by the server's owner in Settings."""

from __future__ import annotations

import json
import logging
import re
import secrets
import time
from dataclasses import asdict, dataclass
from typing import Literal
from urllib.parse import urlsplit

import httpx
import jwt
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.db import new_session
from backend.app.core.logging import log
from backend.app.core.security import decrypt, encrypt
from backend.app.models import ServerSecret

NAME = "github_app"
PERMISSIONS = {"checks": "write", "contents": "read", "metadata": "read", "pull_requests": "write"}


class AppError(Exception):
    """A message for the person setting up the App."""


@dataclass(frozen=True)
class GitHubApp:
    app_id: str
    slug: str
    client_id: str
    client_secret: str
    private_key: str
    webhook_secret: str
    source: Literal["environment", "settings"] = "settings"

    @property
    def complete(self) -> bool:
        return all((self.app_id, self.slug, self.client_id, self.client_secret, self.private_key))

    def token(self) -> str:
        now = int(time.time())
        return jwt.encode({"iat": now - 60, "exp": now + 540, "iss": self.app_id}, self.private_key, "RS256")


def github_app() -> GitHubApp | None:
    s = get_settings()
    if s.github_configured:
        return GitHubApp(s.github_app_id, s.github_app_slug, s.github_client_id, s.github_client_secret, s.private_key,
                         s.github_webhook_secret, "environment")
    with new_session() as db:
        saved = db.get(ServerSecret, NAME)
        text = decrypt(saved.encrypted) if saved else None
    if saved and text is None:
        log("the saved GitHub App cannot be read because SECRET_KEY changed; enter it again", logging.ERROR)
    return GitHubApp(**json.loads(text)) if text else None


def webhook_secret() -> str:
    app = github_app()
    return (app.webhook_secret if app else "") or get_settings().github_webhook_secret


def save(db: Session, app: GitHubApp) -> None:
    encrypted = encrypt(json.dumps(asdict(app)))
    if row := db.get(ServerSecret, NAME):
        row.encrypted = encrypted
    else:
        db.add(ServerSecret(name=NAME, encrypted=encrypted))


def manifest(company: str, webhook_base: str) -> dict:
    """What GitHub shows, already filled in, when the owner creates the App."""
    home = get_settings().public_url
    public = urlsplit(webhook_base).hostname not in {"localhost", "127.0.0.1", None}
    out = {
        "name": f"GitRisk {re.sub(r'[^A-Za-z0-9 -]', '', company)[:20].strip()} {secrets.token_hex(2)}".replace("  ", " "),
        "url": home, "redirect_url": f"{home}/api/github/app/created", "callback_urls": [f"{home}/api/github/callback"],
        "public": True,  # so that it can also be installed on projects owned by another account
        "request_oauth_on_install": True, "default_permissions": PERMISSIONS,
        # GitHub refuses local addresses, so without a public one notifications are off and this address is never called.
        "hook_attributes": {"url": f"{webhook_base if public else 'https://example.com'}/webhooks/github", "active": public},
    }
    return {**out, "default_events": ["pull_request"]} if public else out


def _http(transport: httpx.BaseTransport | None) -> httpx.Client:
    return httpx.Client(base_url=get_settings().github_api_url, timeout=20, transport=transport, headers={
        "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "gitrisk-ai"})


def from_manifest(code: str, transport: httpx.BaseTransport | None = None) -> GitHubApp:
    """Exchange GitHub's one-time code for the new App's details."""
    if not re.fullmatch(r"[\w-]{1,200}", code, re.ASCII):
        raise AppError("GitHub did not finish creating the app. Start again.")
    try:
        with _http(transport) as http:
            response = http.post(f"/app-manifests/{code}/conversions")
    except httpx.HTTPError as exc:
        raise AppError("GitHub did not answer. Start again in a few minutes.") from exc
    if response.status_code != 201:
        raise AppError("GitHub did not finish creating the app. Start again.")
    data = response.json()
    return GitHubApp(str(data["id"]), data["slug"], data["client_id"], data["client_secret"], data["pem"], data.get("webhook_secret") or "")


def verify(app_id: str, client_secret: str, private_key: str, hook_secret: str, transport: httpx.BaseTransport | None = None) -> GitHubApp:
    """Check typed details with GitHub, which also tells us the App's address and client id."""
    typed = GitHubApp(app_id, "", "", client_secret, private_key.strip() + "\n", hook_secret)
    try:
        token = typed.token()
    except (ValueError, TypeError, jwt.PyJWTError) as exc:
        raise AppError("That file is not a GitHub private key. Choose the .pem file that GitHub downloaded.") from exc
    try:
        with _http(transport) as http:
            about = http.get("/app", headers={"Authorization": f"Bearer {token}"})
            if about.status_code in {401, 404}:
                raise AppError("The App ID and the private key do not belong together. Check both on the app's GitHub page.")
            data = about.raise_for_status().json()
            check = http.post(
                f"/applications/{data['client_id']}/token", auth=(data["client_id"], client_secret), json={"access_token": "check"})
    except httpx.HTTPError as exc:
        raise AppError("GitHub did not answer. Try again in a few minutes.") from exc
    if check.status_code == 401:  # any other answer is about the made-up token, so the secret itself is right
        raise AppError("The client secret is not correct. Generate a new one on the app's GitHub page and copy all of it.")
    return GitHubApp(app_id, data["slug"], data["client_id"], client_secret, typed.private_key, hook_secret)
