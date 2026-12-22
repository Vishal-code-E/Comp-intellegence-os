"""Production hardening: proxy-aware client IPs, the production config
guard, per-host politeness and outbox delivery with retries."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from comi_core.production import UnsafeProductionConfig, enforce, problems
from comi_core.settings import Settings
from comi_api import ratelimit
from comi_worker.hostlimit import HostLimiter
from comi_worker.outbox import LogSender, backoff, get_sender, relay


def _request(peer: str, xff: str | None = None):
    headers = {"x-forwarded-for": xff} if xff is not None else {}
    return SimpleNamespace(client=SimpleNamespace(host=peer), headers=headers)


@pytest.mark.parametrize("hops,xff,expected", [
    (0, "6.6.6.6", "10.0.0.2"),                       # header ignored without trusted proxies
    (1, "203.0.113.7", "203.0.113.7"),                # one load balancer
    (2, "203.0.113.7, 76.76.21.9", "203.0.113.7"),    # Vercel rewrite + tunnel
    (1, "6.6.6.6, 203.0.113.7", "203.0.113.7"),       # spoofed left-hand entry is ignored
    (2, None, "10.0.0.2"),                            # no header: the peer
])
def test_client_ip_honours_trusted_proxy_hops(monkeypatch, hops, xff, expected):
    s = Settings(trusted_proxy_hops=hops)
    monkeypatch.setattr(ratelimit, "get_settings", lambda: s)
    assert ratelimit.client_ip(_request("10.0.0.2", xff)) == expected


def _prod(**overrides) -> Settings:
    base = dict(
        env="production", allow_private_hosts="", inline_checks=False,
        rate_limit_storage="redis://redis:6379/1", secret_key="x" * 48, cookie_secure=True,
        app_base_url="https://compeior.example", public_api_url="https://compeior.example",
        post_login_redirect="https://compeior.example/", outbox_sender="none",
        database_url="postgresql+psycopg://app:secret@db:5432/comi", admin_token="",
    )
    base.update(overrides)
    return Settings(**base)


def test_safe_production_config_passes():
    enforce(_prod())
    assert problems(Settings(env="development", allow_private_hosts="127.0.0.1")) == []


def test_unsafe_production_config_lists_every_problem():
    s = _prod(allow_private_hosts="127.0.0.1", rate_limit_storage="memory://", secret_key="",
              app_base_url="http://localhost:3000", outbox_sender="log", inline_checks=True)
    found = problems(s)
    assert len(found) == 6
    with pytest.raises(UnsafeProductionConfig) as exc:
        enforce(s)
    assert "COMI_ALLOW_PRIVATE_HOSTS" in str(exc.value) and "COMI_APP_BASE_URL" in str(exc.value)


def test_production_refuses_to_take_payments_it_cannot_apply():
    stripe = {"stripe_secret_key": "sk_test_x", "stripe_prices": "price_1=plan:growth@1"}
    assert problems(_prod(**stripe, stripe_webhook_secret="whsec_a,whsec_b")) == []
    assert "COMI_STRIPE_WEBHOOK_SECRET" in problems(_prod(**stripe, stripe_webhook_secret=""))[0]
    assert "COMI_STRIPE_PRICES" in problems(_prod(stripe_secret_key="sk_test_x", stripe_webhook_secret="whsec_a"))[0]


def test_live_payments_are_an_explicit_and_complete_choice():
    ready = {"stripe_secret_key": "rk_live_x", "stripe_prices": "price_1=plan:growth@1", "stripe_webhook_secret": "whsec_a",
             "stripe_live_payments": True, "stripe_portal_configuration": "bpc_1", "stripe_tax": "none",
             "stripe_require_terms": True}
    assert problems(_prod(**ready)) == []
    for missing, name in (({"stripe_live_payments": False}, "LIVE_PAYMENTS"), ({"stripe_tax": ""}, "STRIPE_TAX"),
                          ({"stripe_require_terms": False}, "REQUIRE_TERMS"), ({"stripe_webhook_secret": ""}, "WEBHOOK_SECRET"),
                          ({"stripe_portal_configuration": ""}, "PORTAL"), ({"stripe_secret_key": "sk_test_x"}, "test cards")):
        found = problems(_prod(**{**ready, **missing}))
        assert len(found) == 1 and name in found[0]
    laptop = Settings(env="development", **ready)
    assert "COMI_ENV=production" in problems(laptop)[0]


def test_host_limiter_waits_then_gives_up():
    slept: list[float] = []
    now = [1000.0]

    def sleep(t):
        slept.append(t)
        now[0] += t

    lim = HostLimiter(Settings(host_fetch_rate="2/minute", rate_limit_storage="memory://"),
                      sleep=sleep, clock=lambda: now[0])
    assert lim.acquire("Acme.com") and lim.acquire("acme.com")
    assert lim.acquire("other.com")  # limits are per host
    assert not lim.acquire("acme.com")  # window stays closed within the 10 s wait
    assert sum(slept) == pytest.approx(10.0)


def test_host_limiter_off_when_rate_empty():
    lim = HostLimiter(Settings(host_fetch_rate=""))
    assert all(lim.acquire("acme.com") for _ in range(100))


def test_outbox_sender_selection():
    assert isinstance(get_sender(Settings(outbox_sender="log")), LogSender)
    assert get_sender(Settings(outbox_sender="none")) is None
    with pytest.raises(ValueError):
        get_sender(Settings(outbox_sender="carrier-pigeon"))
    assert backoff(1) == timedelta(seconds=30) and backoff(30) == timedelta(hours=6)


def test_relay_without_sender_leaves_messages_pending():
    assert relay(None, None, datetime.now(timezone.utc)) == 0  # type: ignore[arg-type]
