"""Error tracking through the Sentry protocol (Sentry, or a self-hosted
compatible server such as GlitchTip). Off while COMI_SENTRY_DSN is empty.

Only what is needed to fix a bug leaves the server: the stack trace, the
route and the request ID. Request bodies, cookies, headers, query strings,
IP addresses, task arguments and local variables are not collected.
"""

from __future__ import annotations

import logging
from typing import Any

from comi_core import logs
from comi_core.settings import Settings


def _before_send(event: dict[str, Any], hint: dict[str, Any]) -> dict[str, Any]:
    rid = logs.request_id.get()
    if rid:
        event.setdefault("tags", {})["request_id"] = rid
    record = hint.get("log_record")
    if getattr(record, "fields", {}).get("source") == "browser":
        # All browser errors share one log template; group them by message.
        event["fingerprint"] = ["browser", record.getMessage()]
    return event


def configure(settings: Settings, service: str, **options: Any) -> bool:
    """Start reporting unhandled errors and ``log.error`` calls; returns
    whether it is on. ``options`` override client options (tests)."""
    if not settings.sentry_dsn:
        return False
    import sentry_sdk
    from sentry_sdk.integrations.logging import LoggingIntegration

    sentry_sdk.init(**{
        "dsn": settings.sentry_dsn,
        "environment": settings.env,
        "release": settings.release or None,
        "before_send": _before_send,
        # Report log.error calls (failed emails, billing events, browser errors);
        # do not copy ordinary log lines to the error tracker.
        "integrations": [LoggingIntegration(level=None, event_level=logging.ERROR, breadcrumb_level=None)],
        "data_collection": {
            "user_info": False, "cookies": {"mode": "off"}, "http_headers": {"request": {"mode": "off"}},
            "http_bodies": [], "url_query_params": {"mode": "off"}, "gen_ai": {"inputs": False, "outputs": False},
            "database_query_data": False, "queues": False, "stack_frame_variables": False,
        },
        "max_request_body_size": "never",
        # Breadcrumbs would carry outbound URLs and log text from before the error.
        "max_breadcrumbs": 0,
        **options,
    })
    sentry_sdk.get_global_scope().set_tag("service", service)
    return True
