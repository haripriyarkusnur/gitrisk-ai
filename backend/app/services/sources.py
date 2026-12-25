"""Where pull request contents come from."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from backend.app.integrations.github import LATEST, GitHubClient, GitHubError
from backend.app.models import PullRequest, now
from code_intelligence.changes import ChangedFile
from code_intelligence.parsers import is_supported

FREQUENCY_FILES = 10  # one API request each


@dataclass
class PullRequestContents:
    files: list[ChangedFile]
    snapshot: dict[str, str]  # supported source files at the head commit
    change_frequency: int | None


def from_github(client: GitHubClient, pr: PullRequest, head_sha: str, base_sha: str) -> PullRequestContents:
    repo = pr.repository.full_name
    base = base_sha if pr.number == LATEST else client.merge_base(repo, base_sha, head_sha)
    snapshot = client.snapshot(repo, head_sha)
    files = client.changed_files(repo, pr.number, base, head_sha, snapshot)
    since = (now() - timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        paths = [f.previous_path or f.path for f in files if is_supported(f.path) and f.status != "added"]
        frequency = sum(client.commits_touching(repo, p, base, since) for p in paths[:FREQUENCY_FILES])
    except GitHubError:
        frequency = None  # optional signal: report it as missing instead of failing the analysis
    return PullRequestContents(files, snapshot, frequency)


def from_demo(pr: PullRequest) -> PullRequestContents:
    import difflib

    from demo.pull_requests import PULL_REQUESTS, base_tree

    base = base_tree()
    changes = next(p for p in PULL_REQUESTS if p["number"] == pr.number)["changes"]
    files = []
    for path, new in changes.items():
        old = base.get(path)
        diff = list(difflib.ndiff((old or "").splitlines(), (new or "").splitlines()))
        files.append(ChangedFile(
            path=path, status="added" if old is None else "removed" if new is None else "modified",
            additions=sum(d.startswith("+ ") for d in diff), deletions=sum(d.startswith("- ") for d in diff),
            base_source=old, head_source=new,
        ))
    head = {p: s for p, s in {**base, **changes}.items() if s is not None and is_supported(p)}
    return PullRequestContents(files, head, None)
