"""Celery signals: request IDs that follow a request into its background
tasks, one log line and metrics per task, JSON logs and error tracking.
Imported by celery_app, so the API process that queues tasks has them too."""

from __future__ import annotations

import logging
import time

from celery import signals

from comi_core import error_tracking, logs, metrics
from comi_core.settings import get_settings

log = logging.getLogger(__name__)

REQUEST_ID_HEADER = "comi_request_id"
SENT_AT_HEADER = "comi_sent_at"


@signals.before_task_publish.connect(weak=False)
def _on_publish(headers=None, **_):
    if headers is None:
        return
    rid = logs.request_id.get()
    if rid:
        headers[REQUEST_ID_HEADER] = rid
    # A delayed task (retry) waits on purpose; that is not queue time.
    if headers.get("eta"):
        headers.pop(SENT_AT_HEADER, None)
    else:
        headers[SENT_AT_HEADER] = time.time()


@signals.task_prerun.connect(weak=False)
def _on_start(task_id=None, task=None, **_):
    request = task.request
    logs.request_id.set(getattr(request, REQUEST_ID_HEADER, None) or task_id)
    request.comi_started = time.monotonic()
    sent_at = getattr(request, SENT_AT_HEADER, None)
    if sent_at:
        queue = (request.delivery_info or {}).get("routing_key") or "unknown"
        metrics.observe("comi_task_wait_seconds", time.time() - sent_at, queue=queue)


@signals.task_postrun.connect(weak=False)
def _on_end(task_id=None, task=None, state=None, **_):
    started = getattr(task.request, "comi_started", None)
    seconds = time.monotonic() - started if started is not None else 0.0
    state = (state or "unknown").lower()
    metrics.inc("comi_tasks", task=task.name, state=state)
    metrics.observe("comi_task_duration_seconds", seconds, task=task.name)
    # Tasks are few and slow, so write now: the pool process may be recycled next.
    metrics.flush()
    log.info("task %s %s", task.name, state,
             extra=logs.fields(task=task.name, task_id=task_id, state=state, duration_ms=round(seconds * 1000)))
    logs.request_id.set(None)


@signals.celeryd_init.connect(weak=False)
def _on_worker_init(**_):
    error_tracking.configure(get_settings(), "worker")


@signals.beat_init.connect(weak=False)
def _on_beat_init(**_):
    error_tracking.configure(get_settings(), "beat")


if get_settings().log_json:
    # A receiver on this signal stops Celery from installing its text format.
    @signals.setup_logging.connect(weak=False)
    def _on_setup_logging(**_):
        logs.configure(get_settings())
        # Replaced by the line in _on_end; failures are still logged with a traceback.
        for name in ("celery.app.trace", "celery.worker.strategy"):
            logging.getLogger(name).setLevel(logging.WARNING)
