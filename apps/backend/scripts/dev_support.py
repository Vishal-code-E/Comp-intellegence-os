"""Local development and end-to-end test helpers. Not for production.

Locally no email leaves the machine (COMI_OUTBOX_SENDER=log), so you read
verification, invite and password reset links from here. Refuses to run unless the
database name ends in _dev, _e2e or _test.

  python scripts/dev_support.py verify-link EMAIL [--web http://localhost:3000]
  python scripts/dev_support.py invite-link EMAIL [--web ...]
  python scripts/dev_support.py reset-link EMAIL [--web ...]
  python scripts/dev_support.py create-db                 (creates the configured database if missing)
  python scripts/dev_support.py make-staff EMAIL
  python scripts/dev_support.py set-limit ORG_ID METRIC VALUE
  python scripts/dev_support.py fixture-version VERSION   (no DB; switches the fixture server)
"""

from __future__ import annotations

import argparse
import sys
import uuid

from sqlalchemy import select, update
from sqlalchemy.engine import make_url

from comi_core.db import session_scope
from comi_core.models import Entitlement, Outbox, User
from comi_core.settings import get_settings

LINKS = {"verify-link": ("auth.verify_email", "verify-email"), "invite-link": ("invite.created", "invites/accept"),
         "reset-link": ("auth.password_reset", "reset-password")}
SAFE_SUFFIXES = ("_dev", "_e2e", "_test")


def _guard() -> None:
    name = make_url(get_settings().database_url).database or ""
    if not name.endswith(SAFE_SUFFIXES):
        sys.exit(f"refusing to run against database {name!r}: use a *_dev, *_e2e or *_test database")


def _latest(topic: str, email: str) -> dict:
    with session_scope() as db:
        rows = db.execute(select(Outbox).where(Outbox.topic == topic).order_by(Outbox.created_at.desc())
                          ).scalars().all()
        for row in rows:
            if (row.payload.get("to") or row.payload.get("email", "")).lower() == email.lower():
                return row.payload
    sys.exit(f"no {topic} message for {email}")


def _create_db() -> None:
    """Create the configured (guarded) database if it does not exist."""
    from sqlalchemy import create_engine, text

    url = make_url(get_settings().database_url)
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        if conn.execute(text("select 1 from pg_database where datname = :n"), {"n": url.database}).first() is None:
            conn.execute(text(f'create database "{url.database}"'))  # name already checked by _guard
    admin.dispose()


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in LINKS:
        p = sub.add_parser(name)
        p.add_argument("email")
        p.add_argument("--web", default="http://localhost:3000")
        p.add_argument("--token-only", action="store_true")
    sub.add_parser("create-db")
    sub.add_parser("make-staff").add_argument("email")
    p = sub.add_parser("set-limit")
    p.add_argument("org_id")
    p.add_argument("metric")
    p.add_argument("value", type=int)
    p = sub.add_parser("fixture-version")
    p.add_argument("version")
    p.add_argument("--fixtures", default="http://127.0.0.1:8900")
    args = parser.parse_args()

    if args.cmd == "fixture-version":
        import httpx

        httpx.get(f"{args.fixtures}/__control", params={"scenario": "acme", "version": args.version},
                  trust_env=False).raise_for_status()
        return
    _guard()
    if args.cmd == "create-db":
        _create_db()
        return
    if args.cmd in LINKS:
        topic, path = LINKS[args.cmd]
        token = _latest(topic, args.email)["token"]
        print(token if args.token_only else f"{args.web}/{path}?token={token}")
    elif args.cmd == "make-staff":
        with session_scope() as db:
            done = db.execute(update(User).where(User.email == args.email.lower()).values(is_staff=True)).rowcount
        if not done:
            sys.exit(f"no user {args.email}")
    elif args.cmd == "set-limit":
        with session_scope() as db:
            db.execute(update(Entitlement).where(Entitlement.org_id == uuid.UUID(args.org_id),
                                                 Entitlement.metric == args.metric,
                                                 Entitlement.effective_to.is_(None))
                       .values(limit_value=args.value))


if __name__ == "__main__":
    main()
