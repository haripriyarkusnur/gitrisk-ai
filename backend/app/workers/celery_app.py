from __future__ import annotations

from celery import Celery

from backend.app.core.config import get_settings
from backend.app.core.logging import configure_logging

configure_logging()
app = Celery("gitrisk", broker=get_settings().redis_url)
app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=600,
    task_ignore_result=True,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 7200},
    beat_schedule={"recover-jobs": {"task": "gitrisk.recover", "schedule": 120.0}},
)


@app.task(name="gitrisk.analyze", bind=True, max_retries=None)  # attempts are bounded by run_analysis
def analyze(self, analysis_id: int) -> None:
    from backend.app.services.analysis import RetryLater, run_analysis

    try:
        run_analysis(analysis_id)
    except RetryLater as exc:
        raise self.retry(countdown=exc.seconds, exc=exc) from exc


@app.task(name="gitrisk.recover")
def recover() -> None:
    from backend.app.workers.queue import recover_jobs

    recover_jobs()
