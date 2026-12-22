from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from comi_core.settings import get_settings

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def get_engine(url: str | None = None) -> Engine:
    global _engine, _factory
    if url is not None or _engine is None:
        s = get_settings()
        target = url or s.database_url
        kwargs: dict = {}
        if target.startswith("postgresql"):
            kwargs = dict(pool_size=s.db_pool_size, max_overflow=s.db_max_overflow,
                          pool_timeout=s.db_pool_timeout_s, pool_recycle=s.db_pool_recycle_s)
            if s.db_statement_timeout_ms > 0:
                # A runaway query is cancelled by the server instead of holding a connection.
                kwargs["connect_args"] = {"options": f"-c statement_timeout={s.db_statement_timeout_ms}"}
        # In production, database errors must not carry row values (emails,
        # hashes) into logs or the error tracker.
        _engine = create_engine(target, pool_pre_ping=True, future=True, hide_parameters=s.env == "production",
                                **kwargs)
        _factory = sessionmaker(_engine, expire_on_commit=False)
    return _engine


def session_factory() -> sessionmaker[Session]:
    if _factory is None:
        get_engine()
    assert _factory is not None
    return _factory


@contextmanager
def session_scope() -> Iterator[Session]:
    session = session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
