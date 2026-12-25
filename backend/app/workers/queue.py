"""Hand jobs to Celery, or to a thread pool when TASK_BACKEND=inline (development and single-server hosting)."""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from sqlalchemy import select, update

from backend.app.core.config import get_settings
from backend.app.core.db import new_session
from backend.app.core.logging import log
from backend.app.models import Analysis, now

_pool = ThreadPoolExecutor(max_workers=get_settings().inline_workers, thread_name_prefix="analysis")


def enqueue(analysis_id: int) -> None:
    """Never raises: the job row is already committed, and `recover_jobs` picks up anything lost here."""
    try:
        if get_settings().task_backend == "celery":
            from backend.app.workers.celery_app import analyze

            analyze.apply_async((analysis_id,), retry=False)
        else:
            _pool.submit(_run_inline, analysis_id)
    except Exception as exc:
        log("enqueue failed", logging.ERROR, analysis_id=analysis_id, error=str(exc))


def _run_inline(analysis_id: int) -> None:
    from backend.app.services.analysis import RetryLater, run_analysis

    try:
        run_analysis(analysis_id)
    except RetryLater as exc:
        timer = threading.Timer(exc.seconds, enqueue, (analysis_id,))
        timer.daemon = True
        timer.start()


def recover_jobs(everything: bool = False) -> int:
    """Requeue jobs whose message or worker was lost. `everything` ignores age, for a process restart."""
    age = (lambda minutes: now() + timedelta(days=1)) if everything else (lambda minutes: now() - timedelta(minutes=minutes))
    with new_session() as db:
        # Longer than the 10-minute task limit, so a live worker is never overtaken.
        stale = (Analysis.status == "running") & (Analysis.updated_at < age(15))
        exhausted = stale & (Analysis.attempts >= get_settings().max_attempts)
        db.execute(update(Analysis).where(exhausted).values(
            status="failed", error="The worker stopped during every attempt", completed_at=now()))
        db.execute(update(Analysis).where(stale).values(status="retrying", updated_at=now() - timedelta(hours=2)))
        db.commit()
        lost = db.scalars(select(Analysis.id).where(
            ((Analysis.status == "queued") & (Analysis.updated_at < age(5)))
            | ((Analysis.status == "retrying") & (Analysis.updated_at < age(75)))  # beyond the longest retry delay
        )).all()
    for analysis_id in lost:
        enqueue(analysis_id)
    return len(lost)
