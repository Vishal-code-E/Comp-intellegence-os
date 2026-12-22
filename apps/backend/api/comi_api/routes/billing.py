"""Checkout, add-ons, billing portal and provider webhooks (spec Section 06
"Billing lifecycle", Section 08 ``POST …/billing/checkout`` and
``POST /v1/webhooks/billing``).

Billing actions are Owner only. Card details are entered on provider-hosted
pages and never reach this API. Entitlements change only from verified
provider state (a webhook, or Stripe's response to a paid change), never
from what the browser sends.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from comi_contracts.plans import (
    AddonPurchaseIn, BillingInfo, CheckoutIn, CheckoutOut, PortalOut, WebhookAck,
)
from comi_core.db import session_scope
from comi_core.models import Addon, Organization, Plan, Subscription, utcnow
from comi_worker import billing as domain
from comi_worker.billing import BillingError
from comi_api.billing import BillingGateway, get_billing
from comi_api.deps import OWNER, OrgContext, audit, get_session, require
from comi_api.errors import ApiError, error_body, not_found

router = APIRouter(prefix="/v1", tags=["billing"])


def api_error(exc: BillingError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message, exc.details)


def lock_subscription(db: Session, org_id: uuid.UUID) -> Subscription:
    """Serialize billing changes per organization (org row, then subscription)."""
    db.execute(select(Organization.id).where(Organization.id == org_id).with_for_update())
    sub = db.execute(
        select(Subscription).where(Subscription.org_id == org_id)
        .order_by(Subscription.current_period_start.desc()).limit(1).with_for_update()
    ).scalar_one_or_none()
    if sub is None:
        raise not_found("subscription")
    return sub


def find_plan(db: Session, code: str, version: int | None) -> Plan:
    stmt = select(Plan).where(Plan.code == code)
    if version is not None:
        stmt = stmt.where(Plan.version == version)
    plan = db.execute(stmt.order_by(Plan.version.desc())).scalars().first()
    if plan is None:
        raise ApiError(404, "unknown_plan", f"plan {code!r} does not exist")
    return plan


def addon_lines(db: Session, wanted: dict[str, int]) -> list[tuple[Addon, int]]:
    lines = []
    for code, qty in sorted(wanted.items()):
        if not 1 <= qty <= 50:
            raise ApiError(422, "invalid_quantity", "add-on quantities must be between 1 and 50",
                           {"code": code, "quantity": qty})
        addon = db.execute(select(Addon).where(Addon.code == code).order_by(Addon.version.desc())
                           ).scalars().first()
        if addon is None:
            raise ApiError(404, "unknown_addon", f"add-on {code!r} does not exist")
        lines.append((addon, qty))
    return lines


def request_key(request: Request) -> str:
    """Provider idempotency key: the Idempotency-Key record when sent (a
    retry is replayed before reaching here), else unique per request."""
    record = getattr(request.state, "idempotency_record_id", None)
    return (record or uuid.uuid4()).hex


def billing_info(sub: Subscription, gateway: BillingGateway, now: datetime) -> BillingInfo:
    state = domain.billing_state(sub, now)
    return BillingInfo(
        provider=gateway.name, checkout_available=gateway.name is not None,
        has_provider_subscription=domain.has_provider_subscription(sub),
        portal_available=gateway.name is not None and bool(sub.provider_customer_id),
        state=state.state, state_reason=state.reason, state_message=domain.REASON_TEXT.get(state.reason or ""),
        payment_failed_at=sub.payment_failed_at, payment_grace_until=sub.payment_grace_until,
        cancel_at_period_end=sub.cancel_at_period_end, trial_ends_at=domain.trial_ends_at(sub),
    )


def checkout_response(result: dict) -> JSONResponse:
    out = CheckoutOut(status=result["status"], checkout_url=result.get("url"))
    return JSONResponse(status_code=200 if out.status == "applied" else 202, content=out.model_dump())


@router.post("/orgs/{org_id}/billing/checkout", status_code=202, response_model=CheckoutOut)
def checkout(body: CheckoutIn, request: Request, ctx: OrgContext = Depends(require(OWNER)),
             db: Session = Depends(get_session), gateway: BillingGateway = Depends(get_billing)):
    """Owner only. Start a subscription (current plan unless ``plan_code``)
    with optional add-ons through hosted checkout. 409
    ``subscription_exists`` when a live subscription exists: change it with
    plan-change or billing/addons instead."""
    sub = lock_subscription(db, ctx.org_id)
    if domain.has_provider_subscription(sub):
        raise ApiError(409, "subscription_exists",
                       "this workspace already has a subscription; change the plan or buy add-ons instead")
    plan = find_plan(db, body.plan_code, body.plan_version) if body.plan_code else db.get(Plan, sub.plan_id)
    assert plan is not None
    lines = addon_lines(db, body.addons)
    try:
        url = gateway.start_checkout(db, ctx.org_id, ctx.user_id, plan, lines, sub.provider_customer_id)
    except BillingError as exc:
        raise api_error(exc)
    audit(db, request, "billing.checkout_started", actor_user_id=ctx.user_id, org_id=ctx.org_id,
          details={"plan": f"{plan.code}@{plan.version}", "addons": {a.code: q for a, q in lines}})
    db.commit()
    return checkout_response({"status": "redirect", "url": url})


@router.post("/orgs/{org_id}/billing/addons", response_model=CheckoutOut,
             responses={202: {"model": CheckoutOut}})
def buy_addons(body: AddonPurchaseIn, request: Request, ctx: OrgContext = Depends(require(OWNER)),
               db: Session = Depends(get_session), gateway: BillingGateway = Depends(get_billing)):
    """Owner only. With a live subscription the add-on is added now with
    proration (200 ``applied`` once paid, or 202 ``action_required`` with a
    hosted invoice to pay); otherwise 202 ``redirect`` to hosted checkout
    for the current plan plus the add-on."""
    now = utcnow()
    sub = lock_subscription(db, ctx.org_id)
    lines = addon_lines(db, {body.code: body.quantity})
    try:
        if domain.has_provider_subscription(sub):
            result = gateway.add_addons(db, sub, lines, now, request_key(request))
        else:
            plan = db.get(Plan, sub.plan_id)
            assert plan is not None
            result = {"status": "redirect", "url": gateway.start_checkout(
                db, ctx.org_id, ctx.user_id, plan, lines, sub.provider_customer_id)}
    except BillingError as exc:
        raise api_error(exc)
    audit(db, request, "billing.addon_requested", actor_user_id=ctx.user_id, org_id=ctx.org_id,
          details={"addon": body.code, "quantity": body.quantity, "result": result["status"]})
    db.commit()
    return checkout_response(result)


@router.post("/orgs/{org_id}/billing/portal", response_model=PortalOut)
def portal(request: Request, ctx: OrgContext = Depends(require(OWNER)), db: Session = Depends(get_session),
           gateway: BillingGateway = Depends(get_billing)):
    """Owner only. The provider's portal: payment method, invoices and
    cancellation (plan changes happen here, so downgrades keep the
    selection flow)."""
    if gateway.name is None:
        raise ApiError(503, "billing_not_configured", "no payment provider is configured")
    sub = lock_subscription(db, ctx.org_id)
    if not sub.provider_customer_id:
        raise ApiError(409, "no_billing_account", "start a subscription first; there is no billing account yet")
    try:
        url = gateway.portal_url(ctx.org_id, sub.provider_customer_id)
    except BillingError as exc:
        raise api_error(exc)
    audit(db, request, "billing.portal_opened", actor_user_id=ctx.user_id, org_id=ctx.org_id)
    db.commit()
    return PortalOut(url=url)


@router.post("/webhooks/billing", response_model=WebhookAck,
             responses={400: {"description": "signature verification failed"},
                        500: {"description": "stored but not processed; the provider retries"}})
async def webhook(request: Request, gateway: BillingGateway = Depends(get_billing)):
    """Provider webhook. The signature and replay window are verified before
    anything is stored; each event is stored once and processed at most
    once, in any order. A failure answers 500 so the provider redelivers."""
    body = await request.body()
    try:
        event = gateway.verify_webhook({k.lower(): v for k, v in request.headers.items()}, body)
    except BillingError as exc:
        raise api_error(exc)

    def work() -> tuple[str, str | None, bool]:
        with session_scope() as db:
            row, duplicate = gateway.ingest(db, event, utcnow())
            return row.status, row.outcome, duplicate

    status, outcome, duplicate = await run_in_threadpool(work)
    if status not in ("processed", "ignored"):
        return JSONResponse(status_code=500, content=error_body(
            request, "billing_event_failed", "the event was stored but could not be processed",
            {"outcome": outcome}))
    return WebhookAck(received=True, status=status, outcome=outcome, duplicate=duplicate)
