"""Administration commands.

    python -m backend.app.cli create-admin --org "Acme" --email you@acme.com --name "You"
    python -m backend.app.cli seed-demo
    python -m backend.app.cli analyze-public encode/httpx 3000
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import secrets
from datetime import timedelta

from sqlalchemy import select

from backend.app.core.config import get_settings
from backend.app.core.db import new_session
from backend.app.core.security import hash_password
from backend.app.models import Deployment, Organization, PullRequest, Repository, User, now
from backend.app.services.analysis import run_analysis
from backend.app.services.incidents import add_incident
from backend.app.services.pull_requests import new_analysis, record_event

DEMO_EMAIL = "demo@gitrisk.local"


def create_admin(org: str, email: str, name: str) -> None:
    password = os.environ.get("GITRISK_ADMIN_PASSWORD") or getpass.getpass("Password (12+ characters): ")
    if len(password) < 12:
        raise SystemExit("The password must have at least 12 characters")
    with new_session() as db:
        if db.scalar(select(User.id).where(User.email == email.lower())):
            raise SystemExit("That email address is already registered")
        organization = Organization(name=org)
        db.add(organization)
        db.flush()
        db.add(User(org_id=organization.id, email=email.lower(), name=name, role="admin", password_hash=hash_password(password)))
        db.commit()
    print(f"Created organization {org!r} with admin {email}")


def seed_demo() -> None:
    from demo.incidents import DEPLOYMENTS, INCIDENTS
    from demo.pull_requests import PULL_REQUESTS

    if get_settings().environment == "production":
        raise SystemExit("Refusing to create demo data in production")
    password = os.environ.get("GITRISK_DEMO_PASSWORD") or secrets.token_urlsafe(12)
    with new_session() as db:
        if db.scalar(select(User.id).where(User.email == DEMO_EMAIL)):
            raise SystemExit("Demo data already exists. Delete gitrisk.db and run the migration to start again.")
        org = Organization(name="Demo Company (simulated)")
        db.add(org)
        db.flush()
        db.add(User(org_id=org.id, email=DEMO_EMAIL, name="Demo Admin", role="admin", password_hash=hash_password(password)))
        repository = Repository(org_id=org.id, full_name="demo/shop", is_demo=True)
        db.add(repository)
        db.flush()
        for component, days_ago, regressed in DEPLOYMENTS:
            when = now() - timedelta(days=days_ago)
            db.add(Deployment(
                org_id=org.id, repository_id=repository.id, commit_sha=_sha(component, days_ago), components=[component],
                deployed_at=when, regressed_at=when + timedelta(hours=5) if regressed else None, is_synthetic=True))
        for item in INCIDENTS:
            fields = dict(item)
            occurred = now() - timedelta(days=fields.pop("days_ago"))
            add_incident(db, org.id, repository_id=repository.id, occurred_at=occurred, is_synthetic=True, **fields)
        jobs = []
        for i, item in enumerate(PULL_REQUESTS):
            pr = PullRequest(
                org_id=org.id, repository_id=repository.id, number=item["number"], title=item["title"], body=item["body"],
                author=item["author"], branch=item["branch"], base_branch="main", head_sha=_sha("head", item["number"]),
                base_sha=_sha("base"), github_updated_at=now() - timedelta(hours=i))
            db.add(pr)
            db.flush()
            jobs.append(new_analysis(db, pr, "opened", "demo").id)
        db.commit()
    for job in jobs:
        run_analysis(job)
    print(f"\nDemo ready. Sign in with {DEMO_EMAIL} / {password}")


def _sha(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()


def analyze_public(repo: str, number: int, email: str) -> None:
    """Analyze a public pull request read-only. Nothing is published to GitHub."""
    from backend.app.integrations.github import GitHubClient
    from backend.app.services import analysis as pipeline

    client = GitHubClient(None)
    payload = {"pull_request": client.pull_request(repo, number)}
    with new_session() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            raise SystemExit(f"No user {email}. Run create-admin or seed-demo first.")
        repository = db.scalar(select(Repository).where(Repository.org_id == user.org_id, Repository.full_name == repo))
        if repository is None:
            # No github_id: webhooks never match this row, and it stays inactive so the app cannot publish for it.
            repository = Repository(org_id=user.org_id, full_name=repo, active=False)
            db.add(repository)
            db.flush()
        pr, analysis = record_event(db, repository, payload, "opened", user.email)
        analysis = analysis or new_analysis(db, pr, "manual", user.email, rerun=True)
        db.commit()
        job = analysis.id
    pipeline.publishing.start = pipeline.publishing.finish = pipeline.publishing.fail = lambda *_: None
    pipeline.run_analysis(job)
    with new_session() as db:
        done = db.get(pipeline.Analysis, job)
        print(json.dumps({"status": done.status, "error": done.error, "features": done.features, "report": done.report}, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m backend.app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("create-admin")
    for flag in ("--org", "--email", "--name"):
        admin.add_argument(flag, required=True)
    commands.add_parser("seed-demo")
    public = commands.add_parser("analyze-public")
    public.add_argument("repo")
    public.add_argument("number", type=int)
    public.add_argument("--email", default=DEMO_EMAIL)
    args = vars(parser.parse_args())
    {"create-admin": create_admin, "seed-demo": seed_demo, "analyze-public": analyze_public}[args.pop("command")](**args)


if __name__ == "__main__":
    main()
