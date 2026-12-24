import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from backend.app.api import analysis as analysis_api
from backend.app.api import auth, webhooks
from backend.app.api import coverage as coverage_api
from backend.app.core.config import ROOT, Settings, get_settings
from backend.app.core.db import new_session
from backend.app.core.security import hash_password, sign
from backend.app.integrations.github import GitHubClient, installation_for_user
from backend.app.main import app
from backend.app.models import Analysis, Deployment, Installation, Organization, Repository, User, WebhookDelivery, now
from backend.app.services import analysis as pipeline
from backend.app.services.incidents import add_incident
from backend.app.services.publishing import clean
from backend.app.workers import queue
from backend.tests.fake_github import INSTALLATION, REPO, REPO_ID, FakeGitHub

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
            for name in ("pull_request_id", "analysis_id", "repository_id"):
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
    assert ops.get("/api/models").json()["drift"]["status"] == "insufficient_data"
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
        Settings(environment="production", secret_key=get_settings().secret_key)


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
