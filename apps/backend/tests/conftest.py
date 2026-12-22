import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("COMI_DATABASE_URL", "postgresql+psycopg://comi@localhost:5433/comi_test")
os.environ["COMI_ALLOW_PRIVATE_HOSTS"] = "127.0.0.1"
os.environ["COMI_CONFIRMATIONS_REQUIRED"] = "2"
os.environ["COMI_ADMIN_TOKEN"] = "test-admin-token"
os.environ["COMI_INLINE_CHECKS"] = "false"
os.environ["COMI_COOKIE_SECURE"] = "true"
# DEV-01 auth: test-only secret and a cheap argon2 profile for speed.
os.environ["COMI_SECRET_KEY"] = "test-secret-key-not-for-production-0123456789"
os.environ["COMI_ARGON2_TIME_COST"] = "1"
os.environ["COMI_ARGON2_MEMORY_KIB"] = "1024"
os.environ["COMI_RATE_LIMIT_STORAGE"] = "memory://"
# Fixture pages all live on 127.0.0.1; politeness and the analyze cache have their own tests.
os.environ["COMI_HOST_FETCH_RATE"] = ""
os.environ["COMI_ANALYZE_CACHE_TTL_S"] = "0"
os.environ["COMI_ENV"] = "development"
# Never the developer's Stripe account: billing tests configure a fake.
for _name in ("SECRET_KEY", "WEBHOOK_SECRET", "PRICES", "PORTAL_CONFIGURATION"):
    os.environ[f"COMI_STRIPE_{_name}"] = ""
os.environ["COMI_SENTRY_DSN"] = ""
os.environ["COMI_METRICS_TOKEN"] = ""
os.environ["COMI_PUBLIC_API_URL"] = "https://api.comi.test"
os.environ["COMI_POST_LOGIN_REDIRECT"] = "https://app.comi.test/"
for _name in ("GOOGLE", "MICROSOFT"):
    os.environ[f"COMI_OIDC_{_name}_CLIENT_ID"] = ""
    os.environ[f"COMI_OIDC_{_name}_CLIENT_SECRET"] = ""

from sqlalchemy import text  # noqa: E402

from comi_core import db  # noqa: E402
from comi_core.settings import Settings, get_settings  # noqa: E402
from comi_worker.evidence import LocalEvidenceStore  # noqa: E402
from comi_worker.fetch import SafeFetcher  # noqa: E402
from comi_worker.fixture_server import FixtureServer  # noqa: E402
from comi_worker.robots import RobotsPolicy  # noqa: E402

KEEP = {"plans", "addons", "rate_cards", "alembic_version"}


@pytest.fixture(scope="session")
def settings() -> Settings:
    get_settings.cache_clear()
    s = get_settings()
    s.max_retries = 2
    return s


@pytest.fixture(scope="session")
def migrated_engine(settings):
    env = {**os.environ, "COMI_DATABASE_URL": settings.database_url}
    alembic = [sys.executable, "-m", "alembic"]
    subprocess.run(alembic + ["downgrade", "base"], cwd=ROOT, env=env, check=True, capture_output=True)
    subprocess.run(alembic + ["upgrade", "head"], cwd=ROOT, env=env, check=True, capture_output=True)
    return db.get_engine(settings.database_url)


@pytest.fixture
def session(migrated_engine):
    with migrated_engine.begin() as conn:
        tables = [r[0] for r in conn.execute(text(
            "select tablename from pg_tables where schemaname = 'public'"))]
        wipe = [t for t in tables if t not in KEEP]
        conn.execute(text(f"TRUNCATE {', '.join(wipe)} RESTART IDENTITY CASCADE"))
    s = db.session_factory()()
    yield s
    s.close()


@pytest.fixture
def fixture_server():
    with FixtureServer() as server:
        yield server


@pytest.fixture
def fetcher(settings):
    f = SafeFetcher(settings, sleep=lambda _s: None)
    yield f
    f.close()


@pytest.fixture
def robots(fetcher):
    return RobotsPolicy(fetcher)


@pytest.fixture
def evidence(tmp_path):
    return LocalEvidenceStore(tmp_path / "evidence")
