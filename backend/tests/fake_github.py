"""An in-memory GitHub API holding one repository with one pull request."""

import io
import json
import re
import tarfile
from datetime import UTC, datetime, timedelta

import httpx
import jwt

from backend.tests.conftest import PUBLIC_KEY
from demo.pull_requests import RETRY, base_tree

REPO, REPO_ID, INSTALLATION = "acme/shop", 9001, 5_000_000_001
BASE = "b" * 40


class FakeGitHub:
    def __init__(self):
        self.base, self.commits = base_tree(), {}
        self.public = False  # answer requests without a token, as for a public repository
        self.checks, self.comments, self.requests = {}, {}, []
        self.failures: list[httpx.Response | Exception] = []  # consumed by the next API calls
        self.on_request = lambda request: None
        self.allowed = []  # what the installation may read
        self.parents = True  # False makes every commit the first one
        self.minutes = 0  # when the pull request last changed
        self.push("a" * 40, {"services/payment_service.py": RETRY})

    def push(self, sha, changes):
        self.head, self.commits[sha] = sha, changes

    def event(self, action="opened", minutes=0, **extra):
        updated = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=minutes)
        return {
            "action": action, "installation": {"id": INSTALLATION}, "sender": {"login": "octo"},
            "repository": {"id": REPO_ID, "full_name": REPO},
            "pull_request": {
                "number": 7, "title": "Retry charges", "body": None, "user": {"login": "octo"},
                "html_url": f"https://github.com/{REPO}/pull/7", "updated_at": updated.isoformat().replace("+00:00", "Z"),
                "head": {"ref": "retry", "sha": self.head}, "base": {"ref": "main", "sha": BASE, "repo": {"full_name": REPO}},
            }, **extra,
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path.endswith("/access_tokens"):
            claims = jwt.decode(request.headers["authorization"].split()[1], PUBLIC_KEY, ["RS256"])
            assert claims["iss"] == "42" and str(INSTALLATION) in path
            return httpx.Response(201, json={"token": "inst-token"})
        if self.public and "authorization" not in request.headers:
            assert request.method == "GET"
        else:
            assert request.headers["authorization"] == "Bearer inst-token"
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, Exception):
                raise failure
            return failure
        self.on_request(request)
        body = json.loads(request.content) if request.content else None
        if "/compare/" in path:
            return httpx.Response(200, json={"merge_base_commit": {"sha": BASE}})
        if found := re.search(r"/tarball/(\w+)", path):
            return httpx.Response(200, content=self._archive(found[1]))
        if path == "/installation/repositories":
            return httpx.Response(200, json={"repositories": self.allowed})
        if re.fullmatch(r"/repos/[^/]+/[^/]+", path) and path != f"/repos/{REPO}":
            return httpx.Response(404)
        if path == f"/repos/{REPO}":
            return httpx.Response(200, json={"full_name": REPO, "default_branch": "main"})
        if found := re.search(r"/commits/(\w+)$", path):
            changed = {"README.md": ""} if found[1] == "d" * 40 else self.commits[found[1]]
            return httpx.Response(200, json={"sha": found[1], "files": [
                {"filename": p, "status": "modified" if self.parents and p in self.base else "added", "additions": 5, "deletions": 1}
                for p in changed]})
        if path.endswith("/commits") and "path" not in request.url.params:
            parents = [{"sha": BASE}] if self.parents else []
            return httpx.Response(200, json=[
                {"sha": sha, "html_url": f"https://github.com/{REPO}/commit/{sha}", "author": None, "parents": parents,
                 "commit": {"message": f"{title}\n\nMore", "author": {"name": "Ada"}, "committer": {"date": f"2026-01-0{day}T00:00:00Z"}}}
                for sha, title, day in (("d" * 40, "Edit the README", 3), (self.head, "Update shop", 2))])
        if found := re.search(r"/pulls/(\d+)$", path):
            return httpx.Response(200, json=self.event(minutes=self.minutes)["pull_request"]) if found[1] == "7" else httpx.Response(404)
        if request.url.host == "raw.githubusercontent.com":
            return httpx.Response(200, text=self.base[path.split(f"/{REPO}/{BASE}/")[1]])
        if path.endswith("/pulls/7/files"):
            files = [{"filename": p, "status": "modified" if p in self.base else "added", "additions": 5, "deletions": 1}
                     for p in self.commits[self.head]]
            return httpx.Response(200, json=files)
        if found := re.search(r"/contents/(.+)", path):
            assert request.url.params["ref"] == BASE
            return httpx.Response(200, text=self.base[found[1]])
        if path.endswith("/commits"):
            return httpx.Response(200, json=[{}, {}, {}])
        if path.endswith("/check-runs"):
            check_id = 30_000_000_000 + len(self.checks)
            self.checks[check_id] = body
            return httpx.Response(201, json={"id": check_id})
        if found := re.search(r"/check-runs/(\d+)", path):
            self.checks[int(found[1])].update(body)
            return httpx.Response(200, json={"id": int(found[1])})
        if path.endswith("/issues/7/comments"):
            self.comments[3_000_000_000] = body["body"]
            return httpx.Response(201, json={"id": 3_000_000_000})
        if "/issues/comments/" in path:
            self.comments[3_000_000_000] = body["body"]
            return httpx.Response(200, json={"id": 3_000_000_000})
        raise AssertionError(f"unexpected request {request.method} {path}")

    def _archive(self, sha):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            for name, text in {**self.base, **self.commits[sha]}.items():
                info = tarfile.TarInfo(f"acme-shop-{sha[:7]}/{name}")
                info.size = len(text.encode())
                archive.addfile(info, io.BytesIO(text.encode()))
        return buffer.getvalue()


__all__ = ["BASE", "INSTALLATION", "REPO", "REPO_ID", "FakeGitHub"]
