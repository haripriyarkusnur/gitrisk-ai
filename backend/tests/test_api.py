import base64
import hashlib
import hmac
import json
import os
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from backend.app.api import analysis as analysis_api
from backend.app.api import auth, webhooks
from backend.app.api import coverage as coverage_api
from backend.app.api import github as github_api
from backend.app.core import security
from backend.app.core.config import DEV_SECRET, ROOT, Settings
from backend.app.core.db import new_session
from backend.app.core.security import hash_password, sign
from backend.app.integrations import github as github_client
from backend.app.integrations import github_app
from backend.app.integrations.github import GitHubClient, GitHubError, installation_for_user
from backend.app.main import app
from backend.app.models import Analysis, Deployment, Installation, Organization, Repository, ServerSecret, User, WebhookDelivery, now
from backend.app.services import analysis as pipeline
from backend.app.services import pull_requests, risk
from backend.app.services.incidents import add_incident
from backend.app.services.publishing import clean
from backend.app.services.repositories import upsert_repositories
from backend.app.workers import queue
from backend.tests.conftest import PUBLIC_KEY
from backend.tests.fake_github import INSTALLATION, REPO, REPO_ID, FakeGitHub
from ml import registry

PASSWORD = "correct horse battery"
HASH = hash_password(PASSWORD)


@pytest.fixture(scope="session", autouse=True)
def schema():
    config = Config(ROOT / "alembic.ini")
    config.set_main_option("script_location", str(ROOT / "infrastructure" / "migrations"))
    command.upgrade(config, "head")
    command.check(config)


class World:
    """Two organizations, one connected repository, and a queue the test drains by hand."""

    def __init__(self, monkeypatch):
        self.github, self.queue, self.delays = FakeGitHub(), [], []
        with new_session() as db:
            db.execute(delete(Organization))
            db.execute(delete(WebhookDelivery))
            db.execute(delete(ServerSecret))
            db.commit()
            acme, rival = Organization(name="Acme"), Organization(name="Rival")
            db.add_all([acme, rival])
            db.flush()
            for org, role in ((acme, "admin"), (acme, "developer"), (acme, "devops"), (rival, "admin")):
                email = f"{role}@{org.name.lower()}.test"
                db.add(User(org_id=org.id, email=email, name=role, role=role, password_hash=HASH))
            db.add(Installation(id=INSTALLATION, org_id=acme.id, account="acme"))
            db.flush()
            repository = Repository(org_id=acme.id, installation_id=INSTALLATION, github_id=REPO_ID, full_name=REPO)
            db.add(repository)
            db.commit()
            self.acme, self.rival, self.repository = acme.id, rival.id, repository.id
        for module in (webhooks, analysis_api, coverage_api):
            monkeypatch.setattr(module, "enqueue", self.queue.append)
        GitHubClient._tokens.clear()
        transport = httpx.MockTransport(self.github)
        monkeypatch.setattr(pipeline, "make_client", lambda pr: GitHubClient(pr.repository.installation_id, transport))
        auth._failures.clear()
        auth._signups.clear()

    def work(self):
        """Run queued jobs, following retries immediately."""
        while self.queue:
            job = self.queue.pop(0)
            try:
                pipeline.run_analysis(job)
            except pipeline.RetryLater as exc:
                self.delays.append(exc.seconds)
                self.queue.append(job)

    def hook(self, payload, event="pull_request", delivery=None, secret="hook-secret"):
        body = json.dumps(payload).encode()
        signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return TestClient(app).post("/webhooks/github", content=body, headers={
            "X-Hub-Signature-256": signature, "X-GitHub-Event": event, "X-GitHub-Delivery": delivery or str(uuid.uuid4())})

    def client(self, email="admin@acme.test"):
        client = TestClient(app)
        assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
        return client

    def analyses(self):
        with new_session() as db:
            return db.scalars(select(Analysis).where(Analysis.org_id == self.acme).order_by(Analysis.id)).unique().all()


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch)


# --- PRD section 9 ---------------------------------------------------------------------------------


def test_new_pull_request_is_analyzed_and_published(world):
    assert world.hook(world.github.event()).json()["status"] == "queued"
    world.work()
    [a] = world.analyses()
    assert (a.status, a.head_sha, a.triggered_by) == ("completed", "a" * 40, "github:octo")
    assert a.changes["symbols"][0]["name"] == "process_payment"
    assert "services/order_service" in a.report["impacted_components"]
    assert a.features["change_frequency"] == 3
    [check] = world.github.checks.values()
    assert check["head_sha"] == "a" * 40 and check["status"] == "completed" and check["conclusion"] == "neutral"
    assert check["details_url"] == f"https://app.example/pull-requests/{a.pull_request_id}?analysis={a.id}"
    assert "a" * 12 in check["output"]["summary"] and "heuristic-v2" in check["output"]["summary"]
    assert world.github.comments == {}  # comments are opt-in


def test_new_commit_outdates_the_previous_result(world):
    world.hook(world.github.event())
    world.work()
    world.github.push("c" * 40, {"README.md": "docs\n"})
    world.hook(world.github.event("synchronize", minutes=1))
    client = world.client()
    [item] = client.get("/api/pull-requests").json()["items"]
    assert item["analysis"]["status"] == "queued" and item["analysis"]["risk_level"] is None  # old result not shown as latest
    world.work()
    detail = client.get(f"/api/pull-requests/{item['id']}").json()
    assert [(h["head_sha"][0], h["is_current"]) for h in detail["history"]] == [("c", True), ("a", False)]
    assert detail["analysis"]["risk_level"] == "LOW"
    new, old = detail["history"]
    compared = client.get("/api/analyses/compare", params={"previous": old["id"], "latest": new["id"]}).json()
    assert compared["score_change"] < 0 and "services/order_service" in compared["components"]["removed"]


def test_job_for_an_outdated_commit_is_superseded_without_analysis(world):
    world.hook(world.github.event())
    world.github.push("c" * 40, {"README.md": "docs\n"})
    world.hook(world.github.event("synchronize", minutes=1))
    world.work()
    assert [a.status for a in world.analyses()] == ["superseded", "completed"]


def test_push_during_analysis_does_not_let_the_old_result_overwrite_the_comment(world):
    world.client().patch(f"/api/repositories/{world.repository}", json={"post_comment": True})

    def push_midway(request):
        if "/tarball/" in request.url.path:
            world.github.on_request = lambda r: None
            old = world.github.head
            world.github.push("c" * 40, {"README.md": "docs\n"})
            world.hook(world.github.event("synchronize", minutes=1))
            world.github.head = old

    world.github.on_request = push_midway
    world.hook(world.github.event())
    pipeline.run_analysis(world.queue.pop(0))
    assert world.github.comments == {}
    world.github.head = "c" * 40
    world.work()
    assert "c" * 12 in world.github.comments[3_000_000_000]


def test_duplicate_and_out_of_order_webhooks(world):
    first = world.github.event()
    assert world.hook(first, delivery="d1").json()["status"] == "queued"
    assert world.hook(first, delivery="d1").json()["status"] == "duplicate"
    assert world.hook(first, delivery="d2").json()["status"] == "unchanged"  # same commit, new delivery
    world.github.push("c" * 40, {"README.md": "docs\n"})
    world.hook(world.github.event("synchronize", minutes=5))
    assert world.hook(first, delivery="d3").json()["status"] == "unchanged"  # late event keeps the newer head
    world.work()
    assert [a.head_sha[0] for a in world.analyses()] == ["a", "c"]
    with new_session() as db:
        assert db.scalar(select(func.count()).select_from(Analysis)) == 2


def test_changed_base_branch_triggers_a_new_run_but_title_edit_does_not(world):
    world.hook(world.github.event())
    world.work()
    assert world.hook(world.github.event("edited", 1, changes={"title": {}})).json()["status"] == "unchanged"
    assert world.hook(world.github.event("edited", 2, changes={"base": {}})).json()["status"] == "queued"
    assert [a.run for a in world.analyses()] == [0, 1]


def test_claiming_a_job_twice_runs_it_once(world):
    world.hook(world.github.event())
    job = world.queue.pop()
    pipeline.run_analysis(job)
    before = len(world.github.requests)
    pipeline.run_analysis(job)
    assert len(world.github.requests) == before


@pytest.mark.parametrize("failure", [
    httpx.Response(502), httpx.ConnectError("down"), httpx.Response(403, headers={"retry-after": "90"}),
])
def test_github_outage_is_retried(world, failure):
    world.github.failures = [failure]
    world.hook(world.github.event())
    world.work()
    [a] = world.analyses()
    assert (a.status, a.attempts, a.error) == ("completed", 2, None)
    assert world.delays[0] >= (90 if isinstance(failure, httpx.Response) and failure.status_code == 403 else 10)


def test_retries_are_bounded_then_marked_failed(world):
    world.github.failures = [httpx.Response(500)] * 10
    world.hook(world.github.event())
    world.work()
    [a] = world.analyses()
    assert (a.status, a.attempts) == ("failed", 4) and "HTTP 500" in a.error
    assert world.delays == sorted(world.delays) and len(world.delays) == 3


def test_permanent_error_is_not_retried(world):
    world.github.failures = [httpx.Response(404)]
    world.hook(world.github.event())
    world.work()
    assert (world.analyses()[0].status, world.analyses()[0].attempts) == ("failed", 1)


def test_failure_after_the_check_started_closes_the_check(world, monkeypatch):
    monkeypatch.setattr(pipeline, "analyze_changes", lambda files: 1 / 0)
    world.hook(world.github.event())
    world.work()
    [a], [check] = world.analyses(), world.github.checks.values()
    assert a.error == "Internal error (ZeroDivisionError)"
    assert check["status"] == "completed" and check["output"]["title"] == "Analysis failed"


def test_similar_incident_is_retrieved_with_its_source_and_simulated_ones_are_not(world):
    with new_session() as db:
        common = {"description": "Charges were retried and customers paid twice", "incident_type": "integration",
                  "severity": "SEV1", "occurred_at": now(), "component": "services/payment_service",
                  "repository_id": world.repository, "root_cause": "process_payment retried payment_gateway.charge"}
        add_incident(db, world.acme, key="INC-1", title="Double charge after retry", source_url="https://wiki.example/1", **common)
        add_incident(db, world.acme, key="SIM-1", title="Double charge after retry", is_synthetic=True, **common)
        add_incident(db, world.rival, key="RIV-1", title="Double charge after retry", **{**common, "repository_id": None})
        db.commit()
    world.hook(world.github.event())
    world.work()
    [incident] = world.analyses()[0].report["historical_incidents"]
    assert incident["incident_id"] == "INC-1" and incident["source_url"] == "https://wiki.example/1"
    assert incident["comparability"] == "strong"


def test_unsupported_language_is_reported(world):
    world.github.push("d" * 40, {"main.go": "package main\n"})
    world.hook(world.github.event())
    world.work()
    report = world.analyses()[0].report
    assert any("main.go: unsupported file type" in x for x in report["limitations"])
    assert report["impacted_components"] == []


# --- access control --------------------------------------------------------------------------------


def test_webhook_signature_is_required(world):
    assert world.hook(world.github.event(), secret="wrong").status_code == 401
    assert TestClient(app).post("/webhooks/github", content=b"{}").status_code == 401
    assert world.analyses() == []


def test_other_organizations_get_404_everywhere(world):
    world.hook(world.github.event())
    world.work()
    [a] = world.analyses()
    rival = world.client("admin@rival.test")
    for url in (
        f"/api/analyses/{a.id}", f"/api/pull-requests/{a.pull_request_id}", f"/api/repositories/{world.repository}/graph",
        f"/api/analyses/compare?previous={a.id}&latest={a.id}",
    ):
        assert rival.get(url).status_code == 404, url
    assert rival.post(f"/api/pull-requests/{a.pull_request_id}/analyses").status_code == 404
    assert rival.patch(f"/api/repositories/{world.repository}", json={"restricted": True}).status_code == 404
    assert rival.get("/api/pull-requests").json()["total"] == 0
    assert rival.get("/api/repositories").json() == [] and rival.get("/api/overview").json()["analyzed"] == 0


def test_restricted_repository_needs_a_grant(world):
    world.hook(world.github.event())
    world.work()
    pr = world.analyses()[0].pull_request_id
    admin, developer = world.client(), world.client("developer@acme.test")
    url = f"/api/pull-requests/{pr}"
    assert developer.get(url).status_code == 200
    admin.patch(f"/api/repositories/{world.repository}", json={"restricted": True})
    assert developer.get(url).status_code == 404 and admin.get(url).status_code == 200
    admin.patch(f"/api/repositories/{world.repository}", json={"granted_user_ids": [developer.get("/api/me").json()["id"]]})
    assert developer.get(url).status_code == 200


def test_every_api_route_requires_a_session(world):
    client = TestClient(app)
    checked = 0
    for path, methods in app.openapi()["paths"].items():
        if not path.startswith("/api") or path.startswith("/api/auth"):
            continue
        for method in methods:
            url = path.replace("{", "").replace("}", "")
            for name in ("pull_request_id", "analysis_id", "repository_id", "user_id"):
                url = url.replace(name, "1")
            response = client.request(method, url, json={})
            assert response.status_code in {401, 422}, (method, url)
            checked += response.status_code == 401
    assert checked >= 15


def test_roles_and_login_limits(world):
    developer = world.client("developer@acme.test")
    assert developer.get("/api/users").status_code == 403 and developer.get("/api/audit").status_code == 403
    client = TestClient(app)
    bad = {"email": "admin@acme.test", "password": "wrong"}
    assert [client.post("/api/auth/login", json=bad).status_code for _ in range(11)] == [401] * 10 + [429]
    client.cookies.set("gitrisk_session", sign("github-install", {"uid": 1}, 60))
    assert client.get("/api/me").status_code == 401  # a token for one purpose is not valid for another


def test_installation_must_belong_to_the_github_user():
    def handler(installations):
        def respond(request):
            if request.url.path == "/login/oauth/access_token":
                return httpx.Response(200, json={"access_token": "t"})
            return httpx.Response(200, json={"installations": installations})
        return httpx.MockTransport(respond)

    mine = {"id": 5, "app_id": 42, "account": {"login": "acme"}}
    assert installation_for_user("code", 5, handler([mine])) == mine
    assert installation_for_user("code", 6, handler([mine])) is None
    assert installation_for_user("code", 5, handler([{**mine, "app_id": 1}])) is None


def test_install_callback_rejects_forged_state_and_claimed_installation(world, monkeypatch):
    from backend.app.api import github

    monkeypatch.setattr(github, "installation_for_user", lambda code, i: {"id": i, "account": {"login": "acme"}})
    rival = world.client("admin@rival.test")
    uid = rival.get("/api/me").json()["id"]
    params = {"code": "c", "installation_id": INSTALLATION, "state": "forged"}
    location = rival.get("/api/github/callback", params=params, follow_redirects=False).headers["location"]
    assert "expired" in location
    params["state"] = sign("github-install", {"uid": uid}, 60)
    location = rival.get("/api/github/callback", params=params, follow_redirects=False).headers["location"]
    assert "another%20organization" in location


def test_uninstall_disconnects_repositories(world):
    world.hook({"action": "deleted", "installation": {"id": INSTALLATION}}, event="installation")
    assert world.hook(world.github.event()).json()["status"] == "ignored"
    assert world.client().get("/api/repositories").json()[0]["active"] is False


# --- other endpoints -------------------------------------------------------------------------------


def test_search_filter_and_manual_rerun(world):
    world.hook(world.github.event())
    world.work()
    client = world.client()
    count = lambda **params: client.get("/api/pull-requests", params=params).json()["total"]  # noqa: E731
    assert count(q="#7") == count(q="7") == count(q="retry") == count(risk="HIGH") + count(risk="MEDIUM") == 1
    assert count(q="8") == count(q="%") == count(risk="LOW") == count(repository_id=world.repository + 1) == 0
    pr = client.get("/api/pull-requests").json()["items"][0]["id"]
    first = client.post(f"/api/pull-requests/{pr}/analyses").json()
    assert client.post(f"/api/pull-requests/{pr}/analyses").json() == {**first, "status": "already_running"}
    world.work()
    assert [(a.run, a.triggered_by) for a in world.analyses()] == [(0, "github:octo"), (1, "admin@acme.test")]
    actions = [e["action"] for e in client.get("/api/audit").json()]
    assert actions.count("analysis.requested") == 2


def test_graph_explorer(world):
    world.hook(world.github.event())
    world.work()
    client, url = world.client(), f"/api/repositories/{world.repository}/graph"
    assert "services/payment_service.py::process_payment" in [n["id"] for n in client.get(url, params={"search": "PROCESS"}).json()["nodes"]]
    graph = client.get(url, params={"focus": "services/payment_service.py::process_payment", "depth": 2}).json()
    levels = {n["id"]: n["level"] for n in graph["nodes"]}
    assert levels["services/order_service.py::complete_order"] == 1 and levels["api/orders.py::complete"] == 2
    assert levels["services/payment_gateway.py::charge"] == -1
    assert {"source": "services/order_service.py::complete_order", "target": "services/payment_service.py::process_payment",
            "kind": "calls", "provenance": "observed"}.items() <= next(
        e for e in graph["edges"] if e["source"].endswith("complete_order") and e["target"].endswith("process_payment")).items()
    assert client.get(url, params={"focus": "nope"}).json()["nodes"] == []


def test_deployment_outcomes_feed_the_failure_rate(world):
    ops = world.client("devops@acme.test")
    start = datetime.now(UTC) - timedelta(days=60)
    for i in range(5):
        body = {"repository_id": world.repository, "commit_sha": f"{i:040x}", "components": ["services/payment_service"],
                "deployed_at": (start + timedelta(days=i)).isoformat()}
        deployment = ops.post("/api/deployments", json=body).json()["id"]
    incident = {"key": "INC-9", "title": "Outage", "description": "x", "deployment_id": deployment, "incident_type": "logic",
                "severity": "SEV2", "occurred_at": (start + timedelta(days=5)).isoformat()}
    assert world.client("developer@acme.test").post("/api/incidents", json=incident).status_code == 403
    assert ops.post("/api/incidents", json=incident).status_code == 201
    assert ops.post("/api/incidents", json=incident).status_code == 409
    world.hook(world.github.event())
    world.work()
    assert world.analyses()[0].features["historical_failure_rate"] == 0.2
    assert ops.get("/api/models").json()["recorded"] == {"deployments": 5, "failures": 1}
    with new_session() as db:
        assert db.scalar(select(func.count()).select_from(Deployment)) == 5


def test_lost_jobs_are_recovered(world, monkeypatch):
    world.hook(world.github.event())
    world.queue.clear()
    monkeypatch.setattr(queue, "enqueue", world.queue.append)
    assert queue.recover_jobs() == 0  # too recent to be considered lost
    with new_session() as db:
        db.query(Analysis).update({"status": "running", "attempts": 1, "updated_at": now() - timedelta(minutes=30)})
        db.commit()
    assert queue.recover_jobs() == 1
    world.work()
    assert world.analyses()[0].status == "completed"
    with new_session() as db:
        db.query(Analysis).update({"status": "running", "attempts": 4, "updated_at": now() - timedelta(minutes=30)})
        db.commit()
    assert queue.recover_jobs() == 0 and world.analyses()[0].status == "failed"


def test_published_text_cannot_inject_markup():
    text = clean("![x](http://evil.test) @everyone <img src=x> `a`\n# Title")
    assert "](" not in text.replace("\\](", "") and "@everyone" not in text and "://" not in text
    assert "\\<img" in text and "\n" not in text


def test_production_refuses_the_development_secret():
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(environment="production", secret_key=DEV_SECRET)


def test_observed_export_uses_only_features_known_before_release(world):
    from ml.data.export_observed import export

    world.hook(world.github.event())
    world.work()
    analysis = world.analyses()[0]
    with new_session() as db:
        db.query(Analysis).update({"completed_at": now() - timedelta(days=30)})
        for days, regressed, synthetic in ((40, None, False), (20, 2, False), (15, 9, False), (3, None, False), (20, 2, True)):
            when = now() - timedelta(days=days)
            db.add(Deployment(
                org_id=world.acme, repository_id=world.repository, pull_request_id=analysis.pull_request_id, commit_sha="a" * 40,
                deployed_at=when, regressed_at=when + timedelta(days=regressed) if regressed else None, is_synthetic=synthetic))
        db.commit()
    frame = export(world.acme)
    # Dropped: released before analysis, window still open, simulated. A regression after 9 days is outside the window.
    assert frame["regression_within_7d"].tolist() == [1, 0] and set(frame.data_source) == {"observed"}


def lcov(path, covered, total):
    return f"SF:{path}\n" + "".join(f"DA:{n},{int(n <= covered)}\n" for n in range(1, total + 1)) + "end_of_record\n"


def test_coverage_upload_updates_the_report(world):
    world.hook(world.github.event())
    world.work()
    assert world.analyses()[0].features["test_coverage"] is None
    assert world.client("developer@acme.test").post(f"/api/repositories/{world.repository}/coverage-token").status_code == 403
    token = world.client().post(f"/api/repositories/{world.repository}/coverage-token").json()["token"]
    ci = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    url = f"/api/coverage?commit={'a' * 40}"
    absolute = lcov("/home/runner/work/shop/shop/services/payment_service.py", 3, 4)
    assert ci.post(url, content=absolute).json() == {"files": 1, "analyses_started": 1}
    assert ci.post(url, content=absolute).json()["analyses_started"] == 0  # nothing new
    world.work()
    latest = world.analyses()[-1]
    assert (latest.trigger, latest.features["test_coverage"]) == ("coverage", 0.75)
    assert "75% covered" in [f["value"] for f in latest.risk["factors"]]
    assert not any("coverage report" in gap for gap in latest.report["missing_evidence"])
    ci.post(url, content=lcov("web/src/money.ts", 1, 1))  # a second language adds to the first
    world.work()
    assert world.analyses()[-1].features["test_coverage"] == 0.75


def test_coverage_of_the_base_commit_is_used_and_disclosed(world):
    token = world.client().post(f"/api/repositories/{world.repository}/coverage-token").json()["token"]
    TestClient(app).post(f"/api/coverage?commit={'b' * 40}", content=lcov("services/payment_service.py", 1, 2),
                         headers={"Authorization": f"Bearer {token}"})
    world.hook(world.github.event())
    world.work()
    [a] = world.analyses()
    assert a.features["test_coverage"] == 0.5
    assert any("measured at the base commit" in x for x in a.report["limitations"])


def test_coverage_upload_rejects_bad_tokens_and_reports(world):
    admin, url = world.client(), f"/api/coverage?commit={'a' * 40}"
    old = admin.post(f"/api/repositories/{world.repository}/coverage-token").json()["token"]
    new = admin.post(f"/api/repositories/{world.repository}/coverage-token").json()["token"]
    send = lambda token, body: TestClient(app).post(url, content=body, headers={"Authorization": f"Bearer {token}"}).status_code  # noqa: E731
    good = lcov("a.py", 1, 1)
    assert send(old, good) == send("", good) == TestClient(app).post(url, content=good).status_code == 401
    assert send(new, "<xml/>") == send(new, "SF:a.py\nDA:x,y\n") == 422
    assert send(new, good) == 202


def test_coverage_paths_match_only_when_unambiguous():
    from backend.app.services.coverage import _lookup

    files = {"/ci/a/src/util.py": [1, 2], "/ci/b/src/util.py": [2, 2], "pkg/core.py": [3, 4]}
    assert _lookup(files, "src/util.py") is None
    assert _lookup(files, "a/src/util.py") == [1, 2]
    assert _lookup(files, "src/pkg/core.py") == [3, 4]


@pytest.mark.parametrize("url", ["postgres://u:p@h/db?sslmode=require", "postgresql://u:p@h/db?sslmode=require"])
def test_hosted_database_addresses_select_the_installed_driver(url):
    assert Settings(database_url=url).database_url == "postgresql+psycopg://u:p@h/db?sslmode=require"


def test_forged_addresses_do_not_bypass_the_login_limit(world):
    bad = {"email": "admin@acme.test", "password": "wrong"}
    for _ in range(auth.ACCOUNT_LIMIT):
        auth._failures["admin@acme.test"].append(auth.time.monotonic())
    assert TestClient(app, client=("203.0.113.9", 1)).post("/api/auth/login", json=bad).status_code == 429


def test_liveness_does_not_need_the_database(monkeypatch):
    from backend.app import main

    monkeypatch.setattr(main, "_internal", False)
    assert TestClient(app).get("/livez").json() == {"status": "ok"}
    assert TestClient(app).get("/metrics").status_code == 404


def test_analysis_records_each_real_step(world):
    from sqlalchemy import event

    seen = []

    def record(target, value, old, initiator):
        seen.append(value)

    event.listen(Analysis.stage, "set", record)
    try:
        world.hook(world.github.event())
        world.work()
    finally:
        event.remove(Analysis.stage, "set", record)
    assert seen == ["mapping", "scoring", "writing", "publishing"]
    assert world.analyses()[0].stage == "publishing" and world.analyses()[0].report


# --- Without a terminal: create a company, add members, paste a link --------------------------------


SIGNUP = {"organization": " New Co ", "name": "Ada", "email": "Ada@New.test", "password": PASSWORD}


def test_signup_creates_a_separate_company_and_its_admin_can_add_members(world):
    ada = TestClient(app)
    assert ada.get("/api/auth/options").json() == {"signup": True}
    created = ada.post("/api/auth/signup", json=SIGNUP)
    assert created.status_code == 201 and (created.json()["organization"], created.json()["role"]) == ("New Co", "admin")
    assert ada.get("/api/me").json()["email"] == "ada@new.test"
    assert ada.get("/api/repositories").json() == [] and len(ada.get("/api/users").json()) == 1
    assert TestClient(app).post("/api/auth/signup", json={**SIGNUP, "email": "ADMIN@acme.test"}).status_code == 409
    assert TestClient(app).post("/api/auth/signup", json={**SIGNUP, "email": "b@new.test", "password": "short"}).status_code == 422
    assert TestClient(app).post("/api/auth/signup", json={**SIGNUP, "email": "b@new.test", "organization": "  "}).status_code == 422
    member = {"name": "Bo", "email": "bo@new.test", "role": "developer", "password": PASSWORD}
    assert ada.post("/api/users", json=member).status_code == 201
    assert world.client("bo@new.test").get("/api/me").json()["organization"] == "New Co"


@pytest.mark.parametrize(("setting", "users", "expected"), [(None, True, 403), (None, False, 201), (True, True, 201), (False, False, 403)])
def test_signup_on_a_live_server(world, monkeypatch, setting, users, expected):
    if not users:
        with new_session() as db:
            db.execute(delete(Organization))
            db.commit()
    live = Settings(_env_file=None, environment="production", secret_key="x" * 40, open_signup=setting)
    monkeypatch.setattr(auth, "get_settings", lambda: live)
    client = TestClient(app)
    assert client.get("/api/auth/options").json() == {"signup": expected == 201}
    response = client.post("/api/auth/signup", json=SIGNUP)
    assert response.status_code == expected
    if expected == 201:
        assert "Secure" in response.headers["set-cookie"]


def test_signup_attempts_are_limited(world):
    taken = {**SIGNUP, "email": "admin@acme.test"}
    codes = [TestClient(app).post("/api/auth/signup", json=taken).status_code for _ in range(auth.SIGNUP_LIMIT + 1)]
    assert codes == [409] * auth.SIGNUP_LIMIT + [429]


@pytest.fixture
def by_link(world, monkeypatch):
    """The other company, which has no GitHub App, pasting links to a public repository."""
    world.github.public = True
    transport = httpx.MockTransport(world.github)
    monkeypatch.setattr(pull_requests, "GitHubClient", lambda installation: GitHubClient(installation, transport))
    return world


URL = f"https://github.com/{REPO}/pull/7"


def test_a_pasted_link_is_analyzed_without_writing_to_github(by_link):
    client = by_link.client("admin@rival.test")
    added = client.post("/api/pull-requests", json={"url": f" {URL}/files?x=1 "}).json()
    assert added["status"] == "queued"
    by_link.work()
    pr = client.get(f"/api/pull-requests/{added['pull_request_id']}").json()
    assert pr["analysis"]["status"] == "completed" and pr["analysis"]["risk_level"]
    report = client.get(f"/api/analyses/{pr['analysis']['id']}").json()
    assert "process_payment" in {s["name"] for s in report["changes"]["symbols"]}
    assert not by_link.github.checks and not by_link.github.comments
    assert all(r.method == "GET" and "authorization" not in r.headers for r in by_link.github.requests)
    assert client.post("/api/pull-requests", json={"url": URL}).json() == {**added, "status": "already_analyzed"}
    assert by_link.client().get(f"/api/pull-requests/{pr['id']}").status_code == 404  # Acme cannot see it

    by_link.github.push("c" * 40, {"services/payment_service.py": "def process_payment(amount):\n    return amount\n"})
    by_link.github.minutes = 1
    assert client.post(f"/api/pull-requests/{pr['id']}/analyses").json()["status"] == "queued"
    by_link.work()
    again = client.get(f"/api/pull-requests/{pr['id']}").json()
    assert again["head_sha"] == "c" * 40 and again["analysis"]["status"] == "completed" and len(again["history"]) == 2


def test_a_link_to_a_connected_repository_uses_the_connection(by_link):
    admin = by_link.client()
    assert admin.post("/api/pull-requests", json={"url": URL.upper().replace("/PULL/", "/pull/")}).json()["status"] == "queued"
    by_link.work()
    assert len(by_link.github.checks) == 1 and len(admin.get("/api/repositories").json()) == 1
    admin.patch(f"/api/repositories/{by_link.repository}", json={"restricted": True})
    assert by_link.client("developer@acme.test").post("/api/pull-requests", json={"url": URL}).status_code == 404


def test_link_problems_are_explained(by_link):
    client = by_link.client("admin@rival.test")
    add = lambda url: client.post("/api/pull-requests", json={"url": url})  # noqa: E731
    for bad in ("", "hello", f"https://evil.test/{REPO}/pull/7", f"https://github.com.evil.test/{REPO}/pull/7",
                "https://github.com/acme/../pull/7", "https://github.com/acme", f"https://github.com/{REPO}/pull/0", f"https://github.com/{REPO}/tree/main", f"https://x@github.com/{REPO}/pull/7"):
        assert add(bad).status_code == 422, bad
    assert not by_link.github.requests
    assert "private" in add(URL.replace("/7", "/8")).json()["detail"]
    by_link.github.failures = [httpx.Response(403, headers={"x-ratelimit-remaining": "0", "retry-after": "600"})]
    limited = add(URL)
    assert limited.status_code == 503 and "10 min" in limited.json()["detail"]
    assert client.get("/api/repositories").json() == []  # failures leave nothing behind


def test_connecting_github_later_keeps_the_history_of_a_linked_repository(by_link):
    client = by_link.client("admin@rival.test")
    client.post("/api/pull-requests", json={"url": URL})
    with new_session() as db:
        installation = Installation(id=77, org_id=by_link.rival, account="rival")
        db.add(installation)
        db.flush()
        upsert_repositories(db, installation, [{"id": 555, "full_name": REPO}])
        db.commit()
    [repository] = client.get("/api/repositories").json()
    assert repository["active"] and not repository["is_public_link"]
    assert client.get("/api/pull-requests").json()["total"] == 1


def test_admin_edits_and_deletes_members(world):
    admin, developer = world.client(), world.client("developer@acme.test")
    ids = {u["email"].split("@")[0]: u["id"] for u in admin.get("/api/users").json()}
    dev = f"/api/users/{ids['developer']}"
    edited = admin.patch(dev, json={"name": " Dee ", "email": "DEE@acme.test", "role": "qa"}).json()
    assert (edited["name"], edited["email"], edited["role"]) == ("Dee", "dee@acme.test", "qa")
    assert developer.get("/api/me").json()["role"] == "qa"  # still signed in, with the new role
    assert admin.patch(dev, json={"email": "devops@acme.test"}).status_code == 409
    assert admin.patch(dev, json={"password": "short"}).status_code == 422
    assert admin.patch(dev, json={"password": "a completely new one"}).status_code == 200
    assert developer.get("/api/me").status_code == 401  # a new password ends old sessions
    assert developer.post("/api/auth/login", json={"email": "dee@acme.test", "password": "a completely new one"}).status_code == 200

    outsider, devops = world.client("admin@rival.test"), world.client("devops@acme.test")
    for client, status in ((outsider, 404), (devops, 403)):
        assert client.patch(dev, json={"name": "x"}).status_code == client.delete(dev).status_code == status
    admin.patch(f"/api/repositories/{world.repository}", json={"restricted": True, "granted_user_ids": [ids["developer"]]})
    assert admin.delete(dev).status_code == 204 and admin.delete(dev).status_code == 404
    assert developer.get("/api/me").status_code == 401
    assert admin.get("/api/repositories").json()[0]["granted_user_ids"] == []
    log = admin.get("/api/audit").json()
    assert log[0]["action"] == "user.deleted" and "a completely new one" not in json.dumps(log)


def test_a_company_keeps_an_admin(world):
    admin = world.client()
    ids = {u["email"].split("@")[0]: u["id"] for u in admin.get("/api/users").json()}
    me, devops = f"/api/users/{ids['admin']}", f"/api/users/{ids['devops']}"
    assert admin.delete(me).status_code == 409 and admin.patch(me, json={"role": "qa"}).status_code == 409
    assert admin.patch(me, json={"password": "my very own new one"}).status_code == 200
    assert admin.get("/api/me").status_code == 200  # changing your own password keeps you signed in
    assert admin.patch(devops, json={"role": "admin"}).status_code == 200
    assert admin.patch(me, json={"role": "qa"}).status_code == 200 and admin.get("/api/users").status_code == 403


def test_a_deleted_members_session_does_not_open_a_new_account_with_the_same_id(world):
    old = world.client("admin@rival.test")
    with new_session() as db:
        user = db.scalar(select(User).where(User.email == "admin@rival.test"))
        org, reused = user.org_id, user.id
        db.delete(user)
        db.commit()
        db.add(User(id=reused, org_id=org, email="other@rival.test", name="Other", role="admin", password_hash=hash_password(PASSWORD)))
        db.commit()
    assert old.get("/api/me").status_code == 401


def test_simulated_model_is_never_served(world, monkeypatch):
    monkeypatch.setattr(risk, "get_settings", lambda: Settings(_env_file=None, risk_scorer="model"))
    world.hook(world.github.event())
    world.work()
    [done] = world.analyses()
    assert done.risk["kind"] == "heuristic" and done.risk["model"] is None
    client = world.client()
    page = client.get("/api/models").json()
    assert (page["scorer"], page["active_version"], page["versions"], page["drift"]) == ("heuristic", None, [], None)
    assert page["recorded"] == {"deployments": 0, "failures": 0} and len(page["rules"]) == 10
    assert client.get("/api/settings").json()["risk_scorer"] == "heuristic"


def test_a_model_trained_on_real_outcomes_is_served(world, monkeypatch):
    real = registry.RiskModel(registry.REGISTRY / (registry.REGISTRY / "CURRENT").read_text(encoding="utf-8").strip())
    real.metadata = {**real.metadata, "is_synthetic": False}
    monkeypatch.setattr(registry, "current_model", lambda: real)
    monkeypatch.setattr(risk, "get_settings", lambda: Settings(_env_file=None, risk_scorer="model"))
    world.hook(world.github.event())
    world.work()
    assert world.analyses()[0].risk["kind"] == "model"
    assert world.client().get("/api/models").json()["active_version"] == real.metadata["version"]


@pytest.mark.parametrize("ending", ["", "/", ".git", "?tab=readme-ov-file"])
def test_a_project_link_analyzes_its_newest_code_change(by_link, ending):
    client = by_link.client("admin@rival.test")
    added = client.post("/api/pull-requests", json={"url": f"https://github.com/{REPO}{ending}"}).json()
    by_link.work()
    found = client.get(f"/api/pull-requests/{added['pull_request_id']}").json()
    assert (found["number"], found["title"], found["head_sha"], found["author"]) == (0, "Update shop", "a" * 40, "Ada")  # not the README
    assert found["analysis"]["status"] == "completed"
    report = client.get(f"/api/analyses/{found['analysis']['id']}").json()
    assert "process_payment" in {s["name"] for s in report["changes"]["symbols"]} and report["impact"]["impacted"]
    by_link.github.push("c" * 40, {"services/payment_service.py": "def process_payment(amount):\n    return amount\n"})
    client.post(f"/api/pull-requests/{found['id']}/analyses")
    by_link.work()
    assert client.get(f"/api/pull-requests/{found['id']}").json()["head_sha"] == "c" * 40


def test_a_projects_first_commit_can_be_analyzed(by_link):
    by_link.github.parents = False
    client = by_link.client("admin@rival.test")
    added = client.post("/api/pull-requests", json={"url": f"https://github.com/{REPO}"}).json()
    by_link.work()
    found = client.get(f"/api/pull-requests/{added['pull_request_id']}").json()
    assert found["analysis"]["status"] == "completed", found["analysis"]["error"]


def test_the_latest_commit_of_a_connected_project_is_not_posted_to_github(by_link):
    client = by_link.client()
    added = client.post("/api/pull-requests", json={"url": f"https://github.com/{REPO}"}).json()
    by_link.work()
    assert client.get(f"/api/pull-requests/{added['pull_request_id']}").json()["analysis"]["status"] == "completed"
    assert not by_link.github.checks and not by_link.github.comments


def test_a_private_project_works_as_soon_as_access_is_given_on_github(by_link):
    """Without webhooks the server only learns about new access by asking."""
    by_link.github.public = False
    with new_session() as db:
        db.execute(delete(Repository))
        db.commit()
    hidden = lambda request: httpx.Response(404) if "authorization" not in request.headers else by_link.github(request)  # noqa: E731
    pull_requests.GitHubClient = lambda installation: GitHubClient(installation, httpx.MockTransport(hidden))  # undone by the fixture
    client, body = by_link.client(), {"url": f"https://github.com/{REPO}"}
    refused = client.post("/api/pull-requests", json=body)
    assert refused.status_code == 404 and "private" in refused.json()["detail"]
    by_link.github.allowed = [{"id": REPO_ID, "full_name": REPO}]
    assert by_link.client("admin@rival.test").post("/api/pull-requests", json=body).status_code == 404  # not their connection
    assert client.post("/api/pull-requests", json=body).json()["status"] == "queued"
    by_link.work()
    assert client.get("/api/pull-requests").json()["items"][0]["analysis"]["status"] == "completed"


def _reader(monkeypatch, answer):
    """A client for public repositories on a server that has a GITHUB_TOKEN, and the requests it sends."""
    monkeypatch.setattr(github_client, "get_settings", lambda: Settings(_env_file=None, github_token=" owner-token\n"))
    seen = []

    def handle(request):
        seen.append((request.url.path, request.headers.get("authorization")))
        return answer(request)
    return GitHubClient(None, httpx.MockTransport(handle)), seen


def test_the_servers_token_reads_public_projects(monkeypatch):
    client, seen = _reader(monkeypatch, lambda r: httpx.Response(200, json={"private": False, "number": 7}))
    assert client.pull_request(REPO, 7)["number"] == client.pull_request(REPO, 7)["number"] == 7
    assert len(seen) == 3 and {auth for _, auth in seen} == {"Bearer owner-token"}  # checked to be public once


def test_the_servers_token_never_shows_a_private_project(monkeypatch):
    client, seen = _reader(monkeypatch, lambda r: httpx.Response(200, json={"private": True}))
    for read in (lambda: client.pull_request(REPO, 7), lambda: client.latest_commit(REPO), lambda: client.snapshot(REPO, "a" * 40)):
        with pytest.raises(GitHubError) as refused:
            read()
        assert not refused.value.retryable
    assert {path for path, _ in seen} == {f"/repos/{REPO}"}


def test_an_expired_token_does_not_stop_public_links(monkeypatch):
    client, seen = _reader(monkeypatch, lambda r: httpx.Response(401) if "authorization" in r.headers else httpx.Response(200, json={"number": 7}))
    assert client.pull_request(REPO, 7)["number"] == 7
    assert [auth for _, auth in seen] == ["Bearer owner-token", None]


# --- GitHub App entered in the dashboard -----------------------------------------------------------


KEY = os.environ["GITHUB_PRIVATE_KEY"]
CREATED = {"id": 42, "slug": "gitrisk-acme", "client_id": "cid", "client_secret": "new-client-secret", "pem": KEY, "webhook_secret": "new-hook-secret"}


@pytest.fixture
def unlinked(world, monkeypatch):
    """A server without GitHub details, and a GitHub that knows one App."""
    world.environment = "development"

    def settings():
        return Settings(_env_file=None, environment=world.environment, secret_key="s" * 40, public_url="https://app.example",
                        github_app_id="", github_private_key="", github_app_slug="", github_client_id="", github_client_secret="",
                        github_webhook_secret="")

    def respond(request):
        if request.url.path == "/app-manifests/good/conversions":
            return httpx.Response(201, json=CREATED)
        if request.url.path == "/app":
            claims = jwt.decode(request.headers["authorization"].split()[1], PUBLIC_KEY, ["RS256"])
            return httpx.Response(200, json=CREATED) if claims["iss"] == "42" else httpx.Response(401)
        if request.url.path == "/applications/cid/token":
            right = "Basic " + base64.b64encode(b"cid:new-client-secret").decode()
            return httpx.Response(404 if request.headers["authorization"] == right else 401)
        return httpx.Response(404)

    for module in (github_app, github_api):
        monkeypatch.setattr(module, "get_settings", settings)
    real = github_app._http
    monkeypatch.setattr(github_app, "_http", lambda _: real(httpx.MockTransport(respond)))
    return world


def test_owner_creates_the_github_app_from_the_dashboard(unlinked):
    client = unlinked.client()
    assert client.get("/api/settings").json()["github_configured"] is False
    form = client.post("/api/github/app/manifest").json()
    sent = json.loads(form["manifest"])
    assert sent["redirect_url"] == "https://app.example/api/github/app/created" and sent["hook_attributes"]["active"]
    assert sent["default_permissions"]["contents"] == "read" and len(sent["name"]) <= 34
    state = form["action"].split("state=")[1]

    def back(who, **params):
        return who.get("/api/github/app/created", params=params, follow_redirects=False).headers["location"]

    assert "error=" in back(client, code="good", state="forged") and "error=" in back(client, code="bad", state=state)
    assert "error=" in back(unlinked.client("admin@rival.test"), code="good", state=state)  # someone else's setup
    assert github_app.github_app() is None
    assert back(client, code="good", state=state).endswith("/settings?app=ready")
    settings = client.get("/api/settings")
    assert settings.json()["github_configured"] and settings.json()["github_app"]["slug"] == "gitrisk-acme"
    assert "gitrisk-acme/installations/new" in client.get("/api/github/install", follow_redirects=False).headers["location"]
    everything = settings.text + client.get("/api/audit").text
    with new_session() as db:
        everything += db.get(ServerSecret, "github_app").encrypted
    assert "new-client-secret" not in everything and "PRIVATE KEY" not in everything

    event = unlinked.github.event()
    assert unlinked.hook(event, secret="hook-secret").status_code == 401
    assert unlinked.hook(event, secret="new-hook-secret").json()["status"] == "queued"
    unlinked.work()  # reads the repository with a token made from the saved key
    assert unlinked.analyses()[0].status == "completed"
    assert client.delete("/api/github/app").status_code == 204
    assert client.get("/api/settings").json()["github_configured"] is False


def test_typed_github_details_are_checked_before_saving(unlinked):
    client = unlinked.client()
    good = {"app_id": " 42 ", "client_secret": "new-client-secret", "private_key": KEY}
    for change, problem in (({"app_id": "43"}, "do not belong together"), ({"client_secret": "wrong-secret"}, "client secret is not correct"),
                            ({"private_key": "x" * 200}, "not a GitHub private key")):
        refused = client.put("/api/github/app", json={**good, **change})
        assert refused.status_code == 422 and problem in refused.json()["detail"]
    assert github_app.github_app() is None
    assert client.put("/api/github/app", json=good).status_code == 204
    saved = github_app.github_app()
    assert saved.complete and (saved.slug, saved.client_id) == ("gitrisk-acme", "cid")


def test_only_the_servers_owner_changes_the_github_details(unlinked):
    unlinked.environment = "production"
    owner, other, developer = unlinked.client(), unlinked.client("admin@rival.test"), unlinked.client("developer@acme.test")
    assert owner.post("/api/github/app/manifest").status_code == 200
    for client in (other, developer):
        assert client.post("/api/github/app/manifest").status_code == client.delete("/api/github/app").status_code == 403
        assert client.get("/api/settings").json()["github_app"]["can_manage"] is False


def test_details_from_the_environment_cannot_be_changed_in_the_dashboard(world):
    assert world.client().post("/api/github/app/manifest").status_code == 409


def test_local_servers_do_not_ask_github_for_notifications(monkeypatch):
    sent = github_app.manifest("Ünïcode & Co, a very long company name", "http://localhost:5173")
    assert sent["hook_attributes"]["active"] is False and "default_events" not in sent and len(sent["name"]) <= 34


def test_saved_secrets_need_the_same_secret_key(monkeypatch):
    token = security.encrypt("x")
    assert security.decrypt(token) == "x"
    monkeypatch.setattr(security, "get_settings", lambda: Settings(_env_file=None, secret_key="other" * 10))
    assert security.decrypt(token) is None
