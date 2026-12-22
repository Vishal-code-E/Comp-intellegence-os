"""Idempotency keys for mutations (Section 08).

A POST/PATCH/PUT/DELETE carrying ``Idempotency-Key`` from an authenticated
session is recorded per (user, key) before the handler runs:

* same key, same method/path/body, finished: the stored response is
  replayed with ``idempotent-replayed: true`` and the handler is not run;
* same key, different request: 422 ``idempotency_key_reused``;
* same key while the first request is still running: 409
  ``idempotency_in_progress``.

Responses with status >= 500 are not stored (the record is deleted), so the
client may retry. Handlers can read ``request.state.idempotency_record_id``
to name work after this attempt (see manual checks), or
``request.state.idempotency_key_digest``, which stays the same when the client
retries after a failure, to keep an external side effect from repeating.
Keys are kept 24 hours. Requests without a valid session or CSRF token pass
straight through and are rejected by the route itself.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import timedelta

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from starlette.concurrency import run_in_threadpool

from comi_core.db import session_scope
from comi_core.models import IdempotencyKey, utcnow
from comi_api.deps import csrf_ok, resolve_session
from comi_api.errors import error_body
from comi_api.security import SESSION_COOKIE

HEADER = "idempotency-key"
MUTATING = {"POST", "PATCH", "PUT", "DELETE"}
RETENTION = timedelta(hours=24)
STALE_IN_PROGRESS = timedelta(minutes=5)
REPLAYED_HEADER = "idempotent-replayed"


def _request_hash(request: Request, body: bytes) -> str:
    h = hashlib.sha256()
    for part in (request.method.encode(), request.url.path.encode(), request.url.query.encode(), body):
        h.update(part)
        h.update(b"\x1f")
    return h.hexdigest()


def _begin(request: Request, key: str, req_hash: str) -> uuid.UUID | Response | None:
    now = utcnow()
    with session_scope() as db:
        found = resolve_session(db, request.cookies.get(SESSION_COOKIE))
        if found is None or not csrf_ok(request, found[0]):
            return None
        user_id = found[1].id
        new_id = db.execute(
            insert(IdempotencyKey)
            .values(id=uuid.uuid4(), user_id=user_id, key=key, method=request.method,
                    path=request.url.path, request_hash=req_hash)
            .on_conflict_do_nothing(constraint="uq_idempotency_keys_user_key")
            .returning(IdempotencyKey.id)
        ).scalar_one_or_none()
        if new_id is not None:
            return new_id
        row = db.execute(
            select(IdempotencyKey).where(IdempotencyKey.user_id == user_id, IdempotencyKey.key == key)
            .with_for_update()
        ).scalar_one()
        expired = row.created_at < now - RETENTION
        stale = row.status_code is None and row.created_at < now - STALE_IN_PROGRESS
        if expired or (stale and row.request_hash == req_hash):
            row.method, row.path, row.request_hash = request.method, request.url.path, req_hash
            row.status_code, row.response_body, row.created_at = None, None, now
            return row.id
        if row.request_hash != req_hash:
            return JSONResponse(status_code=422, content=error_body(
                request, "idempotency_key_reused",
                "this Idempotency-Key was already used for a different request"))
        if row.status_code is None:
            return JSONResponse(status_code=409, content=error_body(
                request, "idempotency_in_progress", "a request with this Idempotency-Key is still running"))
        headers = {REPLAYED_HEADER: "true"}
        if row.response_body is None:
            return Response(status_code=row.status_code, headers=headers)
        return JSONResponse(status_code=row.status_code, content=row.response_body, headers=headers)


def _finish(record_id: uuid.UUID, status: int, content: bytes) -> None:
    with session_scope() as db:
        if status >= 500:
            db.execute(delete(IdempotencyKey).where(IdempotencyKey.id == record_id))
            return
        row = db.get(IdempotencyKey, record_id)
        if row is None:
            return
        try:
            body = json.loads(content) if content else None
        except ValueError:
            body = None
        row.status_code, row.response_body = status, body


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def idempotency(request: Request, call_next):
        key = request.headers.get(HEADER)
        if request.method not in MUTATING or key is None:
            return await call_next(request)
        if not (1 <= len(key) <= 200) or not key.isprintable():
            return JSONResponse(status_code=422, content=error_body(
                request, "invalid_idempotency_key", "Idempotency-Key must be 1-200 printable characters"))
        body = await request.body()
        decision = await run_in_threadpool(_begin, request, key, _request_hash(request, body))
        if decision is None:
            return await call_next(request)
        if isinstance(decision, Response):
            return decision
        request.state.idempotency_record_id = decision
        request.state.idempotency_key_digest = hashlib.sha256(
            f"{request.url.path}\x1f{key}".encode()).hexdigest()
        try:
            response = await call_next(request)
            content = b"".join([chunk async for chunk in response.body_iterator])
        except BaseException:
            await run_in_threadpool(_finish, decision, 500, b"")
            raise
        await run_in_threadpool(_finish, decision, response.status_code, content)
        replay = Response(content=content, status_code=response.status_code)
        replay.raw_headers = list(response.raw_headers)
        return replay
