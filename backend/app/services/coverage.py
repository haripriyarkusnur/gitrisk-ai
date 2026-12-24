"""Test coverage uploaded by CI as LCOV, the format both coverage.py and Vitest/Jest can write."""

from __future__ import annotations

import hashlib
import posixpath
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Analysis, CoverageReport, PullRequest, Repository
from backend.app.services.pull_requests import new_analysis

MAX_FILES = 20_000


def new_token() -> tuple[str, str]:
    token = "grc_" + secrets.token_urlsafe(32)
    return token, token_hash(token)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()  # the token is random, so a slow hash adds nothing


def parse_lcov(text: str) -> dict[str, list[int]]:
    """Return {path: [covered lines, measurable lines]}."""
    files: dict[str, dict[int, bool]] = {}
    current: dict[int, bool] | None = None
    for line in text.splitlines():
        key, _, value = line.strip().partition(":")
        if key == "SF":
            path = posixpath.normpath(value.replace("\\", "/"))
            current = files.setdefault(path, {})
            if len(files) > MAX_FILES:
                raise ValueError("The report lists too many files")
        elif key == "DA" and current is not None:
            try:
                number, hits = (int(part) for part in value.split(",")[:2])
            except ValueError as exc:
                raise ValueError(f"Invalid LCOV line: {line[:80]}") from exc
            current[number] = current.get(number, False) or hits > 0
        elif key == "end_of_record":
            current = None
    result = {path: [sum(hits.values()), len(hits)] for path, hits in files.items() if hits}
    if not result:
        raise ValueError("No coverage data found. Upload an LCOV report.")
    return result


def store(db: Session, repository: Repository, sha: str, files: dict[str, list[int]]) -> list[int]:
    """Merge a report into the commit's coverage. Returns analyses to run again because they lacked this data."""
    report = db.scalar(select(CoverageReport).where(
        CoverageReport.repository_id == repository.id, CoverageReport.commit_sha == sha).with_for_update())
    if report is None:
        report = CoverageReport(org_id=repository.org_id, repository_id=repository.id, commit_sha=sha, files={})
        db.add(report)
    merged = {**report.files, **files}  # separate uploads may cover separate languages
    if merged == report.files:
        return []
    report.files = merged
    db.flush()
    jobs = []
    for pr in db.scalars(select(PullRequest).where(PullRequest.repository_id == repository.id, PullRequest.head_sha == sha)):
        status = db.scalar(select(Analysis.status).where(
            Analysis.pull_request_id == pr.id, Analysis.head_sha == sha).order_by(Analysis.id.desc()).limit(1))
        if status in {"completed", "running"}:  # a waiting job will read the new report by itself
            jobs.append(new_analysis(db, pr, "coverage", "ci:coverage", rerun=True).id)
    return jobs


def coverage_of(db: Session, repository: Repository, head_sha: str, base_sha: str, paths: list[str]) -> tuple[float | None, str | None]:
    """Line coverage of the changed files, and the commit it was measured at. Prefers the head commit."""
    for sha in (head_sha, base_sha):
        files = db.scalar(select(CoverageReport.files).where(
            CoverageReport.repository_id == repository.id, CoverageReport.commit_sha == sha))
        found = [lines for path in paths if (lines := _lookup(files or {}, path))]
        if found:
            return round(sum(hit for hit, _ in found) / sum(total for _, total in found), 4), sha
    return None, None


def _lookup(files: dict[str, list[int]], path: str) -> list[int] | None:
    if path in files:
        return files[path]
    # CI often reports absolute paths, or paths relative to a package folder. Accept only an unambiguous match.
    matches = [v for k, v in files.items() if k.endswith("/" + path) or (path.endswith("/" + k) and "/" in k)]
    return matches[0] if len(matches) == 1 else None
