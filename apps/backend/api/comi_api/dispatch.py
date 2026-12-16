"""Dispatch of quota-reserved checks to the worker.

The API reserves the logical check first (comi_worker.quota.reserve), then
hands a WorkItem to the HTTP queue. Celery is the default; with
COMI_INLINE_CHECKS the check runs in-process (development and tests).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

from comi_core.db import session_scope
from comi_core.settings import get_settings
from comi_worker.scheduler import WorkItem

Dispatcher = Callable[[WorkItem], tuple[str, str]]  # -> (job_id, "queued" | "completed")


def collectors():
    from comi_worker.fetch import SafeFetcher
    from comi_worker.robots import RobotsPolicy

    fetcher = SafeFetcher(get_settings())
    return fetcher, RobotsPolicy(fetcher)


def celery_dispatch(item: WorkItem) -> tuple[str, str]:
    from comi_worker.celery_app import fetch_source

    job_id = str(uuid.uuid4())
    fetch_source.apply_async(
        args=[str(item.source_id), item.slot_key, [str(w) for w in item.watch_ids],
              [str(r) for r in item.reservation_ids]],
        task_id=job_id,
    )
    return job_id, "queued"


def inline_dispatch(item: WorkItem) -> tuple[str, str]:
    from comi_worker.evidence import LocalEvidenceStore
    from comi_worker.scheduler import execute

    settings = get_settings()
    fetcher, robots = collectors()
    try:
        with session_scope() as session:
            execute(session, item, fetcher, robots, LocalEvidenceStore(settings.evidence_dir))
    finally:
        fetcher.close()
    return f"inline-{uuid.uuid4()}", "completed"


def get_dispatcher() -> Dispatcher:
    """FastAPI dependency (override in tests)."""
    return inline_dispatch if get_settings().inline_checks else celery_dispatch
