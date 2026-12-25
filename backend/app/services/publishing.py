"""Publish results to GitHub. Every message names its commit, and the check never blocks a merge."""

from __future__ import annotations

import logging
import re

from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.logging import log
from backend.app.integrations.github import LATEST, GitHubClient, GitHubError
from backend.app.models import Analysis, now


def report_url(analysis: Analysis) -> str:
    return f"{get_settings().public_url}/pull-requests/{analysis.pull_request_id}?analysis={analysis.id}"


def _is_private(client: GitHubClient | None, analysis: Analysis) -> bool:
    """Results that stay in the dashboard: demo data, public code added by link, and a project's latest commit."""
    return client is None or client.installation_id is None or analysis.pull_request.number == LATEST


def start(db: Session, client: GitHubClient | None, analysis: Analysis) -> None:
    if _is_private(client, analysis) or analysis.check_run_id is not None:
        return
    repo = analysis.pull_request.repository.full_name
    analysis.check_run_id = client.create_check(repo, analysis.head_sha, report_url(analysis))
    db.commit()


def finish(db: Session, client: GitHubClient | None, analysis: Analysis) -> None:
    if _is_private(client, analysis):
        return
    pr, text = analysis.pull_request, render(analysis)
    title = f"{analysis.risk_level.title()} risk"
    conclusion = "success" if analysis.risk_level == "LOW" else "neutral"
    client.finish_check(pr.repository.full_name, analysis.check_run_id, conclusion, title, text, report_url(analysis))
    # The comment is shared by all commits, so only the newest commit may write it.
    if pr.repository.post_comment and pr.head_sha == analysis.head_sha:
        body = f"### GitRisk AI: {title}\n\n{text}"
        pr.comment_id = client.upsert_comment(pr.repository.full_name, pr.number, pr.comment_id, body)
    analysis.published_at = now()
    db.commit()


def fail(client: GitHubClient | None, analysis: Analysis) -> None:
    _close(client, analysis, "neutral", "Analysis failed", "GitRisk AI could not analyze this commit. No risk was assessed.")


def cancel(client: GitHubClient | None, analysis: Analysis) -> None:
    _close(client, analysis, "cancelled", "Superseded", "A newer commit was pushed before this analysis ran.")


def _close(client, analysis: Analysis, conclusion: str, title: str, text: str) -> None:
    if client is None or analysis.check_run_id is None:
        return
    try:
        repo = analysis.pull_request.repository.full_name
        client.finish_check(repo, analysis.check_run_id, conclusion, title, text, report_url(analysis))
    except GitHubError as exc:
        log("could not close check run", logging.WARNING, analysis_id=analysis.id, error=str(exc))


def clean(text: str) -> str:
    """Repository and model text is untrusted: no markup, links, images or mentions survive."""
    text = " ".join(str(text).split())
    return re.sub(r"([\\`*_\[\]<>|!#])", r"\\\1", text).replace("@", "@\u200b").replace("://", ":\u200b//")


def render(analysis: Analysis) -> str:
    report = analysis.report
    if analysis.risk["kind"] == "model":
        score = f"{report['risk_score']:.0%} probability"
    else:
        score = f"rule-based score {report['risk_score']:.2f}"
    parts = [clean(report["summary"]), f"**Risk: {report['risk_level']}** ({score})"]

    def section(title: str, items: list[str], limit: int = 8) -> None:
        if items:
            more = [f"- and {len(items) - limit} more in the full report"] if len(items) > limit else []
            parts.append("\n".join([f"**{title}**", *(f"- {i}" for i in items[:limit]), *more]))

    section("Findings", [clean(f["statement"]) for f in report["findings"]])
    section("Affected components", [clean(c) for c in report["impacted_components"]])
    section("Recommended tests", [f"{clean(t['title'])}: {clean(t['reason'])}" for t in report["recommended_tests"]], 6)
    section("Similar incidents", [
        f"{clean(i['incident_id'])}: {clean(i['title'])} ({i['comparability']} match)" for i in report["historical_incidents"]
    ], 3)
    section("Limitations", [clean(x) for x in report["limitations"]])
    parts.append(f"[Full report]({report_url(analysis)}) for commit {analysis.head_sha[:12]}, scored by {analysis.scorer_version}.")
    return "\n\n".join(parts)
