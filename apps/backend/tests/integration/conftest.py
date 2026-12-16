import pytest

from comi_api import ratelimit
from comi_api.dispatch import get_dispatcher
from comi_api.main import app


@pytest.fixture
def api(session, settings):
    """Clean database and rate-limit counters for tenant API tests."""
    ratelimit.reset()
    yield settings
    ratelimit.reset()
    app.dependency_overrides.clear()


@pytest.fixture
def dispatched(api):
    """Record dispatched checks instead of queueing them on Celery."""
    calls = []

    def fake(item):
        calls.append(item)
        return f"job-{len(calls)}", "queued"

    app.dependency_overrides[get_dispatcher] = lambda: fake
    yield calls
    app.dependency_overrides.pop(get_dispatcher, None)
