"""GitHub App client: installation tokens, pull request contents, check runs and comments."""

from __future__ import annotations

import io
import logging
import posixpath
import tarfile
import time
from urllib.parse import quote

import httpx

from backend.app.core.config import get_settings
from backend.app.core.logging import log
from backend.app.integrations.github_app import github_app
from code_intelligence.changes import ChangedFile
from code_intelligence.parsers import is_supported

LATEST = 0  # stands in for a pull request number: the newest commit of the default branch, compared with its parent
MAX_FILE = 1_000_000  # bytes
MAX_ARCHIVE = 200_000_000
MAX_SOURCES = 8_000
SKIP_DIRS = {"node_modules", "vendor", "dist", "build", ".venv", "site-packages"}


class GitHubError(Exception):
    """`retryable` separates outages and rate limits from permanent failures."""

    def __init__(self, message: str, retryable: bool, retry_after: int | None = None, status: int | None = None):
        super().__init__(message)
        self.retryable, self.retry_after, self.status = retryable, retry_after, status


class GitHubClient:
    _tokens: dict[int, tuple[str, float]] = {}

    def __init__(self, installation_id: int | None, transport: httpx.BaseTransport | None = None):
        """Without an installation the client can only read public repositories."""
        self.installation_id = installation_id
        self._public_token = "" if installation_id is not None else get_settings().github_token
        self._known_public: set[str] = set()
        self._http = httpx.Client(
            base_url=get_settings().github_api_url, timeout=30, follow_redirects=True, transport=transport,
            headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                     "User-Agent": "gitrisk-ai"},
        )

    def close(self) -> None:
        self._http.close()

    # --- transport ---

    def _token(self) -> str:
        token, expires = self._tokens.get(self.installation_id, ("", 0.0))
        if expires - 120 > time.time():
            return token
        app = github_app()
        if app is None:
            raise GitHubError("This server is no longer linked to GitHub", retryable=False)
        body = self._send(
            "POST", f"/app/installations/{self.installation_id}/access_tokens", headers={"Authorization": f"Bearer {app.token()}"}
        ).json()
        self._tokens[self.installation_id] = (body["token"], time.time() + 3600)
        return body["token"]

    def _send(self, method: str, url: str, **kwargs) -> httpx.Response:
        try:
            response = self._http.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise GitHubError(f"GitHub request failed: {type(exc).__name__}", retryable=True) from exc
        if response.is_success:
            return response
        limited = response.status_code == 429 or (
            response.status_code == 403
            and (response.headers.get("x-ratelimit-remaining") == "0" or "retry-after" in response.headers)
        )
        wait = response.headers.get("retry-after")
        if limited and wait is None and (reset := response.headers.get("x-ratelimit-reset")):
            wait = max(int(reset) - int(time.time()), 1)
        raise GitHubError(
            f"GitHub returned HTTP {response.status_code} for {method} {url.split('?')[0]}",
            retryable=limited or response.status_code >= 500, retry_after=int(wait) if wait else None,
            status=response.status_code,
        )

    def _api(self, method: str, url: str, **kwargs) -> httpx.Response:
        if self.installation_id is not None:
            kwargs["headers"] = {**kwargs.get("headers", {}), "Authorization": f"Bearer {self._token()}"}
        elif self._public_token:
            try:
                return self._send_with_public_token(method, url, **kwargs)
            except GitHubError as exc:
                if exc.retryable or exc.status not in {401, 403}:
                    raise
                log("GitHub refused GITHUB_TOKEN; reading without it", logging.WARNING, status=exc.status)
                self._public_token = ""
        return self._send(method, url, **kwargs)

    def _send_with_public_token(self, method: str, url: str, **kwargs) -> httpx.Response:
        """The token belongs to the server's owner, so it must never show a private repository to a company."""
        auth = {"Authorization": f"Bearer {self._public_token}"}
        repo = "/".join(url.split("/")[2:4]).lower()
        if repo not in self._known_public:
            if self._send("GET", f"/repos/{repo}", headers=auth).json()["private"]:
                raise GitHubError("This repository is private", retryable=False, status=404)
            self._known_public.add(repo)
        return self._send(method, url, **{**kwargs, "headers": {**kwargs.get("headers", {}), **auth}})

    def _pages(self, url: str, key: str | None = None, limit: int = 30, **params):
        for page in range(1, limit + 1):
            body = self._api("GET", url, params={**params, "per_page": 100, "page": page}).json()
            items = body[key] if key else body
            yield from items
            if len(items) < 100:
                return

    # --- reading ---

    def repositories(self) -> list[dict]:
        return list(self._pages("/installation/repositories", key="repositories"))

    def pull_request(self, repo: str, number: int) -> dict:
        return self._api("GET", f"/repos/{repo}/pulls/{number}").json()

    def latest_commit(self, repo: str, look_back: int = 5) -> dict:
        """The newest commit that changed code this app reads, in the form of a pull request."""
        about = self._api("GET", f"/repos/{repo}").json()
        name, branch = about["full_name"], about["default_branch"]
        recent = self._api("GET", f"/repos/{name}/commits", params={"sha": branch, "per_page": look_back}).json()
        chosen = recent[0]
        for commit in recent:
            detail = self._api("GET", f"/repos/{name}/commits/{commit['sha']}").json()
            if any(is_supported(f["filename"]) for f in detail.get("files", [])):
                chosen = commit
                break
        message = chosen["commit"]["message"]
        return {
            "number": LATEST, "title": message.partition("\n")[0] or "No message", "body": message,
            "user": {"login": (chosen.get("author") or {}).get("login") or chosen["commit"]["author"]["name"][:200]},
            "html_url": chosen["html_url"], "updated_at": chosen["commit"]["committer"]["date"],
            "head": {"ref": branch, "sha": chosen["sha"]},
            "base": {"ref": branch, "sha": chosen["parents"][0]["sha"] if chosen["parents"] else "", "repo": {"full_name": name}},
        }

    def merge_base(self, repo: str, base: str, head: str) -> str:
        body = self._api("GET", f"/repos/{repo}/compare/{base}...{head}", params={"per_page": 1}).json()
        return body["merge_base_commit"]["sha"]

    def file_at(self, repo: str, path: str, sha: str) -> str | None:
        try:
            if self.installation_id is None and get_settings().github_api_url == "https://api.github.com":
                # Raw files do not use up the 60 requests an hour an anonymous client has.
                response = self._send("GET", f"https://raw.githubusercontent.com/{repo}/{sha}/{quote(path)}")
            else:
                response = self._api(
                    "GET", f"/repos/{repo}/contents/{quote(path)}", params={"ref": sha},
                    headers={"Accept": "application/vnd.github.raw+json"},
                )
        except GitHubError as exc:
            if exc.retryable:
                raise
            return None
        return response.content.decode("utf-8", "replace") if len(response.content) <= MAX_FILE else None

    def snapshot(self, repo: str, sha: str) -> dict[str, str]:
        """Supported source files at a commit. The archive is read in memory and never unpacked to disk."""
        content = self._api("GET", f"/repos/{repo}/tarball/{sha}").content
        if len(content) > MAX_ARCHIVE:
            raise GitHubError("Repository archive exceeds the size limit", retryable=False)
        files: dict[str, str] = {}
        with tarfile.open(fileobj=io.BytesIO(content), mode="r:gz") as archive:
            for member in archive:
                path = member.name.partition("/")[2]
                if not member.isfile() or not is_supported(path) or member.size > MAX_FILE:
                    continue
                if SKIP_DIRS & set(posixpath.dirname(path).split("/")):
                    continue
                files[path] = archive.extractfile(member).read().decode("utf-8", "replace")
                if len(files) >= MAX_SOURCES:
                    break
        return files

    def changed_files(self, repo: str, number: int, base_sha: str, head_sha: str, head: dict[str, str]) -> list[ChangedFile]:
        out = []
        items = (self._pages(f"/repos/{repo}/commits/{head_sha}", key="files") if number == LATEST
                 else self._pages(f"/repos/{repo}/pulls/{number}/files"))
        for item in items:
            path, status = item["filename"], item["status"]
            previous = item.get("previous_filename")
            file = ChangedFile(
                path=path, status=status if status in {"added", "removed", "renamed"} else "modified",
                additions=item["additions"], deletions=item["deletions"], previous_path=previous,
            )
            if is_supported(path):
                if status != "removed":
                    file.head_source = head.get(path)
                if status != "added":
                    file.base_source = self.file_at(repo, previous or path, base_sha)
            out.append(file)
        return out

    def commits_touching(self, repo: str, path: str, sha: str, since: str) -> int:
        params = {"path": path, "sha": sha, "since": since, "per_page": 100}
        return len(self._api("GET", f"/repos/{repo}/commits", params=params).json())

    # --- writing ---

    def create_check(self, repo: str, sha: str, details_url: str) -> int:
        payload = {"name": "GitRisk AI", "head_sha": sha, "status": "in_progress", "details_url": details_url}
        return self._api("POST", f"/repos/{repo}/check-runs", json=payload).json()["id"]

    def finish_check(self, repo: str, check_id: int, conclusion: str, title: str, summary: str, details_url: str) -> None:
        self._api("PATCH", f"/repos/{repo}/check-runs/{check_id}", json={
            "status": "completed", "conclusion": conclusion, "details_url": details_url,
            "output": {"title": title, "summary": summary[:65000]},
        })

    def upsert_comment(self, repo: str, number: int, comment_id: int | None, body: str) -> int:
        if comment_id is not None:
            try:
                return self._api("PATCH", f"/repos/{repo}/issues/comments/{comment_id}", json={"body": body}).json()["id"]
            except GitHubError as exc:
                if exc.retryable or "404" not in str(exc):
                    raise
        return self._api("POST", f"/repos/{repo}/issues/{number}/comments", json={"body": body}).json()["id"]


def installation_for_user(code: str, installation_id: int, transport: httpx.BaseTransport | None = None) -> dict | None:
    """Return the installation if the GitHub user who authorized us can access it, else None.

    The installation id in the setup redirect is attacker-controlled, so it is never trusted alone.
    """
    settings, app = get_settings(), github_app()
    if app is None:
        return None
    with httpx.Client(timeout=15, transport=transport, headers={"Accept": "application/json"}) as http:
        try:
            token = http.post("https://github.com/login/oauth/access_token", data={
                "client_id": app.client_id, "client_secret": app.client_secret, "code": code,
            }).raise_for_status().json().get("access_token")
            if not token:
                return None
            for page in range(1, 11):
                body = http.get(
                    f"{settings.github_api_url}/user/installations", params={"per_page": 100, "page": page},
                    headers={"Authorization": f"Bearer {token}"},
                ).raise_for_status().json()
                for item in body["installations"]:
                    if item["id"] == installation_id and str(item["app_id"]) == app.app_id:
                        return item
                if len(body["installations"]) < 100:
                    return None
        except httpx.HTTPError as exc:
            raise GitHubError("GitHub sign-in failed", retryable=True) from exc
    return None
