"""The pull request analysis pipeline, from claimed job to published check run."""

from __future__ import annotations

import logging
import random
import time
from dataclasses import asdict

from sqlalchemy import update
from sqlalchemy.orm import Session

from ai_engine.agents.llm import make_llm
from ai_engine.workflows.investigation import investigate
from backend.app.core.config import get_settings
from backend.app.core.db import new_session
from backend.app.core.logging import log
from backend.app.integrations.github import GitHubClient, GitHubError
from backend.app.integrations.graph_store import graph_store
from backend.app.models import Analysis, PullRequest, now
from backend.app.services import publishing, sources
from backend.app.services.incidents import similar_incidents
from backend.app.services.risk import assess_risk
from code_intelligence.changes import analyze_changes
from code_intelligence.impact_analysis import analyze_impact
from code_intelligence.parsers import parse


class RetryLater(Exception):
    def __init__(self, seconds: float):
        super().__init__(f"retry in {seconds:.0f}s")
        self.seconds = seconds


def backoff(attempt: int, retry_after: int | None = None) -> float:
    """Exponential with jitter, bounded at 10 minutes unless GitHub asks for longer (at most an hour)."""
    delay = min(15 * 2 ** (attempt - 1), 600) * random.uniform(0.8, 1.2)
    return max(delay, min(retry_after or 0, 3600))


def make_client(pr: PullRequest) -> GitHubClient | None:
    return None if pr.repository.is_demo else GitHubClient(pr.repository.installation_id)


def _enter(db: Session, analysis: Analysis, stage: str) -> None:
    """Record the step now starting, so the dashboard can show real progress."""
    analysis.stage = stage
    db.commit()


def run_analysis(analysis_id: int) -> None:
    """Run one job. Safe to call twice: only one caller can claim a queued job."""
    with new_session() as db:
        claimed = db.execute(
            update(Analysis).where(Analysis.id == analysis_id, Analysis.status.in_(["queued", "retrying"]))
            .values(status="running", stage="reading", attempts=Analysis.attempts + 1, started_at=now(), updated_at=now(), error=None)
        )
        db.commit()
        if claimed.rowcount == 0:
            return
        analysis = db.get(Analysis, analysis_id)
        pr = analysis.pull_request
        context = {"analysis_id": analysis.id, "org_id": analysis.org_id, "sha": analysis.head_sha, "attempt": analysis.attempts}
        started, client = time.monotonic(), None
        try:
            client = make_client(pr)
            if analysis.head_sha != pr.head_sha:
                analysis.status, analysis.completed_at = "superseded", now()
                db.commit()
                publishing.cancel(client, analysis)
                log("analysis superseded", **context)
                return
            publishing.start(db, client, analysis)
            if analysis.report is None:  # a retry after a publishing failure keeps the finished report
                _analyze(db, client, analysis)
            _enter(db, analysis, "publishing")
            db.refresh(pr)
            publishing.finish(db, client, analysis)
            analysis.status, analysis.completed_at = "completed", now()
            db.commit()
            log("analysis completed", seconds=round(time.monotonic() - started, 2), risk=analysis.risk_level, **context)
        except Exception as exc:
            db.rollback()
            _handle_failure(db, client, analysis_id, exc, context)
        finally:
            if client is not None:
                client.close()


def _handle_failure(db: Session, client, analysis_id: int, exc: Exception, context: dict) -> None:
    known = isinstance(exc, GitHubError)
    analysis = db.get(Analysis, analysis_id)
    analysis.error = str(exc) if known else f"Internal error ({type(exc).__name__})"
    retry = (not known or exc.retryable) and analysis.attempts < get_settings().max_attempts
    analysis.status = "retrying" if retry else "failed"
    analysis.completed_at = None if retry else now()
    db.commit()
    log("analysis attempt failed", logging.ERROR, exc_info=not known, error=str(exc), will_retry=retry, **context)
    if retry:
        raise RetryLater(backoff(analysis.attempts, getattr(exc, "retry_after", None))) from exc
    publishing.fail(client, analysis)


def _analyze(db: Session, client: GitHubClient | None, analysis: Analysis) -> None:
    pr, repository, settings = analysis.pull_request, analysis.pull_request.repository, get_settings()
    contents = (
        sources.from_demo(pr) if client is None else sources.from_github(client, pr, analysis.head_sha, analysis.base_sha)
    )
    _enter(db, analysis, "mapping")
    changes = analyze_changes(contents.files)
    impact = analyze_impact({path: parse(path, text) for path, text in contents.snapshot.items()}, changes)
    _enter(db, analysis, "scoring")
    risk, risk_limitations = assess_risk(db, analysis, changes, impact, contents.change_frequency)
    languages = {f.language for f in (*changes.head_files.values(), *changes.base_files.values())}

    _enter(db, analysis, "writing")
    report = investigate(
        title=pr.title, repository_id=repository.id, changes=changes.to_dict(), impact=impact.to_dict(), risk=risk,
        limitations=[*changes.limitations, *impact.limitations, *risk_limitations],
        find_incidents=lambda text: similar_incidents(
            db, analysis.org_id, text, repository, language=languages.copy().pop() if len(languages) == 1 else None),
        llm=make_llm(settings.llm_provider, settings.llm_api_key, settings.llm_model),
    )
    graph_store().save(analysis.org_id, repository.id, analysis.head_sha, {
        "nodes": [asdict(n) for n in impact.graph.nodes.values()],
        "edges": [asdict(e) for e in impact.graph.edges.values()],
    })
    analysis.changes, analysis.impact, analysis.risk = changes.to_dict(), impact.to_dict(), risk
    analysis.features, analysis.report = risk["features"], report.model_dump()
    analysis.risk_level, analysis.risk_score, analysis.scorer_version = risk["level"], risk["score"], risk["version"]
