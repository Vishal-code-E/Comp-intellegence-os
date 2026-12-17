"""Authentication: email/password sessions, CSRF, rate limits, and OIDC
sign-in against a mocked provider (state, nonce, PKCE, token validation,
verified-email account linking)."""

from __future__ import annotations

import time
from urllib.parse import parse_qs, urlsplit

import pytest
from joserfc.jwk import RSAKey
from sqlalchemy import func, select

from comi_api.main import app
from comi_api.oidc import MSA_CONSUMER_TENANT, get_oidc
from comi_core.db import session_scope
from comi_core.models import AuthSession, User, UserIdentity

from .api_helpers import PASSWORD, create_org, invite_token_for, new_client, register
from .oidc_mock import MockProviders

WORK_TENANT = "72f988bf-86f1-41af-91ab-2d7cd011db47"


def count(model, *where) -> int:
    with session_scope() as db:
        return db.execute(select(func.count()).select_from(model).where(*where)).scalar_one()


# --------------------------------------------------------- email/password


def test_register_login_logout(api):
    client = new_client()
    r = client.post("/v1/auth/register", json={"email": "Ana@Example.com", "password": PASSWORD})
    assert r.status_code == 201
    me = r.json()
    assert me["email"] == "ana@example.com" and me["has_password"] and not me["email_verified"]
    cookie = r.headers["set-cookie"].lower()
    assert "comi_session=" in cookie and "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie
    with session_scope() as db:  # only a digest of the session token is stored
        stored = db.execute(select(AuthSession.token_hash)).scalar_one()
        assert client.cookies["comi_session"] not in stored and len(stored) == 64
        assert db.execute(select(User.password_hash)).scalar_one().startswith("$argon2id$")

    assert client.post("/v1/auth/register", json={"email": "ana@example.com", "password": PASSWORD}
                       ).json()["code"] == "email_taken"
    other = new_client()
    r = other.post("/v1/auth/login", json={"email": "ana@example.com", "password": "wrong password!!"})
    assert r.status_code == 401 and r.json()["code"] == "invalid_credentials"
    r = other.post("/v1/auth/login", json={"email": "nobody@example.com", "password": PASSWORD})
    assert r.status_code == 401 and r.json()["code"] == "invalid_credentials"
    r = other.post("/v1/auth/login", json={"email": "ANA@example.com", "password": PASSWORD})
    assert r.status_code == 200
    csrf = r.json()["csrf_token"]
    assert other.get("/v1/auth/me").json()["id"] == me["id"]

    assert other.post("/v1/auth/logout").status_code == 403  # CSRF header required
    assert other.post("/v1/auth/logout", headers={"x-csrf-token": csrf}).status_code == 204
    assert other.get("/v1/auth/me").status_code == 401
    assert client.get("/v1/auth/me").status_code == 200  # other sessions unaffected


def test_csrf_and_authentication_required(api):
    user = register()
    assert new_client().post("/v1/orgs", json={"name": "x"}).status_code == 401
    r = user.client.post("/v1/orgs", json={"name": "x"})
    assert r.status_code == 403 and r.json()["code"] == "csrf_failed"
    r = user.client.post("/v1/orgs", json={"name": "x"}, headers={"x-csrf-token": "forged"})
    assert r.status_code == 403
    assert user.post("/v1/orgs", json={"name": "x"}).status_code == 201


def test_email_verification(api):
    user = register(verify=False)
    assert user.get("/v1/auth/me").json()["email_verified"] is False
    r = user.client.post("/v1/auth/verify-email", json={"token": "tampered.token.value"})
    assert r.status_code == 400 and r.json()["code"] == "invalid_token"
    from .api_helpers import verify_token_for

    assert user.client.post("/v1/auth/verify-email", json={"token": verify_token_for(user.email)}).status_code == 204
    assert user.get("/v1/auth/me").json()["email_verified"] is True


def test_login_rate_limit(api, monkeypatch, settings):
    monkeypatch.setattr(settings, "login_rate_per_email", "3/minute")
    register("limited@example.com")
    client = new_client()
    codes = [client.post("/v1/auth/login", json={"email": "limited@example.com", "password": "nope nope nope"}
                         ).status_code for _ in range(4)]
    assert codes == [401, 401, 401, 429]
    r = client.post("/v1/auth/login", json={"email": "limited@example.com", "password": PASSWORD})
    assert r.status_code == 429 and r.json()["code"] == "rate_limited" and int(r.headers["retry-after"]) >= 1


def test_structured_validation_errors_carry_request_id(api):
    r = new_client().post("/v1/auth/register", json={"email": "not-an-email", "password": "short"},
                          headers={"x-request-id": "req-123"})
    assert r.status_code == 422 and r.headers["x-request-id"] == "req-123"
    body = r.json()
    assert body["code"] == "validation_error" and body["request_id"] == "req-123"
    assert {tuple(d["loc"]) for d in body["details"]} == {("body", "email"), ("body", "password")}


# ------------------------------------------------------------------- OIDC


@pytest.fixture
def idp(api):
    providers = MockProviders()
    app.dependency_overrides[get_oidc] = providers.registry
    yield providers
    app.dependency_overrides.pop(get_oidc, None)


def test_configured_providers_are_listed(api, idp):
    assert new_client().get("/v1/auth/providers").json() == ["google", "microsoft"]
    app.dependency_overrides.pop(get_oidc)
    assert new_client().get("/v1/auth/providers").json() == []  # test settings configure none


def start(client, provider: str, link: bool = False):
    r = client.get(f"/v1/auth/{provider}/login", params={"link": "true"} if link else None)
    assert r.status_code == 302, r.text
    return r.headers["location"]


def sso(client, idp_obj, claims, *, link=False, overrides=None, sign_with=None, state=None):
    location = start(client, idp_obj.name, link)
    code = idp_obj.authorize(location, claims, overrides=overrides, sign_with=sign_with)
    real_state = parse_qs(urlsplit(location).query)["state"][0]
    return client.get(f"/v1/auth/{idp_obj.name}/callback", params={"code": code, "state": state or real_state})


def google(sub="g-1", email="sam@example.com", verified=True, **extra):
    return {"sub": sub, "email": email, "email_verified": verified, "name": "Sam", **extra}


def test_google_first_sign_in_creates_passwordless_user(idp):
    client = new_client()
    location = start(client, "google")
    q = parse_qs(urlsplit(location).query)
    assert location.startswith("https://accounts.google.test/authorize")
    assert q["code_challenge_method"] == ["S256"] and q["redirect_uri"] == [
        "https://api.comi.test/v1/auth/google/callback"]
    assert "openid" in q["scope"][0].split()
    code = idp.google.authorize(location, google())
    r = client.get("/v1/auth/google/callback", params={"code": code, "state": q["state"][0]})
    assert r.status_code == 303 and r.headers["location"] == "https://app.comi.test/"
    # PKCE: the token request carried a verifier matching the challenge (the mock enforces it).
    assert idp.google.token_requests[-1]["code_verifier"]
    assert "comi_oidc" not in client.cookies  # flow cookie is single use
    me = client.get("/v1/auth/me").json()
    assert me["email"] == "sam@example.com" and me["email_verified"] and not me["has_password"]
    assert [i["provider"] for i in me["identities"]] == ["google"]
    # No password exists, so password login cannot succeed.
    r = new_client().post("/v1/auth/login", json={"email": "sam@example.com", "password": PASSWORD})
    assert r.status_code == 401


def test_returning_user_is_matched_on_subject_not_email(idp):
    first = sso(new_client(), idp.google, google(sub="g-1", email="old@example.com"))
    assert first.status_code == 303
    client = new_client()
    r = sso(client, idp.google, google(sub="g-1", email="renamed@example.com"))
    assert r.status_code == 303
    assert client.get("/v1/auth/me").json()["email"] == "old@example.com"
    assert count(User) == 1


def test_bad_or_missing_state_is_rejected(idp):
    client = new_client()
    r = sso(client, idp.google, google(), state="attacker-state")
    assert r.status_code == 400 and r.json()["code"] == "invalid_state"
    assert client.get("/v1/auth/me").status_code == 401

    # Callback in a browser that never started the flow (login CSRF).
    location = start(new_client(), "google")
    code = idp.google.authorize(location, google())
    state = parse_qs(urlsplit(location).query)["state"][0]
    r = new_client().get("/v1/auth/google/callback", params={"code": code, "state": state})
    assert r.status_code == 400 and r.json()["code"] == "invalid_state"

    # The flow cookie cannot be replayed after use.
    client = new_client()
    location = start(client, "google")
    state = parse_qs(urlsplit(location).query)["state"][0]
    cookie = client.cookies.get("comi_oidc")
    assert client.get("/v1/auth/google/callback", params={
        "code": idp.google.authorize(location, google()), "state": state}).status_code == 303
    replay = new_client()
    replay.cookies.set("comi_oidc", cookie, domain="testserver.local", path="/v1/auth")
    r = replay.get("/v1/auth/google/callback", params={"code": "reused", "state": state})
    assert r.status_code in (400, 401)  # code is single use at the provider


def test_flow_cookie_is_bound_to_provider_and_signed(idp):
    client = new_client()
    location = start(client, "google")
    state = parse_qs(urlsplit(location).query)["state"][0]
    r = client.get("/v1/auth/microsoft/callback", params={"code": "x", "state": state})
    assert r.status_code == 400 and r.json()["code"] == "invalid_state"
    forged = new_client()
    forged.cookies.set("comi_oidc", "eyJwIjoiZ29vZ2xlIn0.forged.sig", domain="testserver.local", path="/v1/auth")
    assert forged.get("/v1/auth/google/callback", params={"code": "x", "state": "s"}).status_code == 400


def test_provider_error_is_reported(idp):
    client = new_client()
    location = start(client, "google")
    state = parse_qs(urlsplit(location).query)["state"][0]
    r = client.get("/v1/auth/google/callback", params={"error": "access_denied", "state": state})
    assert r.status_code == 400 and r.json()["code"] == "provider_error"


@pytest.mark.parametrize("label,overrides", [
    ("bad nonce", {"nonce": "attacker-nonce"}),
    ("missing nonce", {"nonce": None}),
    ("expired", {"exp": int(time.time()) - 3600, "iat": int(time.time()) - 7200}),
    ("wrong audience", {"aud": "someone-else"}),
    ("wrong issuer", {"iss": "https://evil.test"}),
    ("missing sub", {"sub": None}),
    ("multi-aud without azp", {"aud": ["client-123", "other-client"]}),
])
def test_invalid_id_tokens_are_rejected(idp, label, overrides):
    client = new_client()
    r = sso(client, idp.google, google(), overrides=overrides)
    assert r.status_code == 401, label
    assert r.json()["code"] == "invalid_id_token", label
    assert client.get("/v1/auth/me").status_code == 401
    assert count(User) == 0


def test_id_token_signed_by_unknown_key_is_rejected(idp):
    impostor = RSAKey.generate_key(2048, parameters={"kid": "k1"})  # same kid, different key
    r = sso(new_client(), idp.google, google(), sign_with=impostor)
    assert r.status_code == 401 and r.json()["code"] == "invalid_id_token"
    rotated = RSAKey.generate_key(2048, parameters={"kid": "unknown-kid"})
    r = sso(new_client(), idp.google, google(), sign_with=rotated)
    assert r.status_code == 401


def test_unverified_email_cannot_create_an_account(idp):
    r = sso(new_client(), idp.google, google(verified=False))
    assert r.status_code == 403 and r.json()["code"] == "email_not_verified"
    assert count(User) == 0 and count(UserIdentity) == 0


def test_unverified_email_never_auto_links(idp):
    existing = register("sam@example.com")
    r = sso(new_client(), idp.google, google(verified=False))
    assert r.status_code == 409 and r.json()["code"] == "account_exists_login_required"
    assert count(UserIdentity) == 0
    # Signing in with the existing method first, then linking, works.
    r = sso(existing.client, idp.google, google(verified=False), link=True)
    assert r.status_code == 303
    me = existing.get("/v1/auth/me").json()
    assert [i["provider"] for i in me["identities"]] == ["google"] and me["has_password"]
    client = new_client()
    assert sso(client, idp.google, google(verified=False)).status_code == 303
    assert client.get("/v1/auth/me").json()["id"] == existing.id


def test_verified_email_auto_links_to_verified_account(idp):
    existing = register("sam@example.com")
    client = new_client()
    assert sso(client, idp.google, google(email="SAM@example.com")).status_code == 303
    assert client.get("/v1/auth/me").json()["id"] == existing.id
    assert count(User) == 1 and count(UserIdentity) == 1


def test_verified_email_does_not_link_to_unverified_account(idp):
    register("sam@example.com", verify=False)  # possibly pre-registered by someone else
    r = sso(new_client(), idp.google, google())
    assert r.status_code == 409 and r.json()["code"] == "account_exists_unverified"
    assert count(UserIdentity) == 0


def test_identity_conflicts(idp):
    alice = register("alice@example.com")
    bob = register("bob@example.com")
    assert sso(alice.client, idp.google, google(sub="g-alice", email="alice@example.com"), link=True
               ).status_code == 303
    # Bob cannot link Alice's Google identity.
    r = sso(bob.client, idp.google, google(sub="g-alice", email="alice@example.com"), link=True)
    assert r.status_code == 409 and r.json()["code"] == "identity_linked_elsewhere"
    # A second Google identity for Alice (same verified email) is not silently added.
    r = sso(new_client(), idp.google, google(sub="g-alice-2", email="alice@example.com"))
    assert r.status_code == 409 and r.json()["code"] == "identity_conflict"
    # Linking requires a signed-in user.
    assert new_client().get("/v1/auth/google/login", params={"link": "true"}).status_code == 401


def test_linking_flow_bound_to_the_user_who_started_it(idp):
    alice = register("alice@example.com")
    location = start(alice.client, "google", link=True)
    code = idp.google.authorize(location, google(sub="g-x", email="x@example.com"))
    state = parse_qs(urlsplit(location).query)["state"][0]
    alice.post("/v1/auth/logout")  # session ends mid-flow
    r = alice.client.get("/v1/auth/google/callback", params={"code": code, "state": state})
    assert r.status_code == 401 and count(UserIdentity) == 0


def ms(sub="m-1", email="pat@contoso.example", tid=WORK_TENANT, **extra):
    return {"sub": sub, "email": email, "tid": tid, "name": "Pat", **extra}


def test_microsoft_personal_account_email_is_trusted(idp):
    client = new_client()
    r = sso(client, idp.microsoft, ms(email="pat@outlook.example", tid=MSA_CONSUMER_TENANT))
    assert r.status_code == 303
    me = client.get("/v1/auth/me").json()
    assert me["email_verified"] and me["identities"][0]["provider"] == "microsoft"


def test_microsoft_work_account_email_needs_xms_edov(idp):
    r = sso(new_client(), idp.microsoft, ms())
    assert r.status_code == 403 and r.json()["code"] == "email_not_verified"
    register("pat@contoso.example")
    r = sso(new_client(), idp.microsoft, ms())
    assert r.status_code == 409 and r.json()["code"] == "account_exists_login_required"
    client = new_client()
    assert sso(client, idp.microsoft, ms(xms_edov=True)).status_code == 303
    assert client.get("/v1/auth/me").json()["email"] == "pat@contoso.example"


@pytest.mark.parametrize("label,claims,overrides", [
    ("issuer for another tenant", ms(), {"iss": "https://login.microsoftonline.test/"
                                                "00000000-0000-0000-0000-000000000001/v2.0"}),
    ("missing tid", ms(tid=None), {}),
    ("tid not a GUID", ms(tid="contoso"), {}),
])
def test_microsoft_multitenant_issuer_validation(idp, label, claims, overrides):
    r = sso(new_client(), idp.microsoft, claims, overrides=overrides)
    assert r.status_code == 401 and r.json()["code"] == "invalid_id_token", label


def test_sso_user_accepts_invite_for_their_verified_email(idp):
    owner = register()
    org_id = create_org(owner, seats=5)
    inv = owner.post(f"/v1/orgs/{org_id}/invites", json={"email": "sam@example.com", "role": "viewer"}).json()
    client = new_client()
    assert sso(client, idp.google, google()).status_code == 303
    csrf = client.get("/v1/auth/me").json()["csrf_token"]
    r = client.post("/v1/invites/accept", json={"token": invite_token_for(inv["id"])},
                    headers={"x-csrf-token": csrf})
    assert r.status_code == 200 and r.json()["role"] == "viewer"
    assert client.get(f"/v1/orgs/{org_id}").json()["role"] == "viewer"


def test_unknown_or_disabled_provider(api):
    # No providers configured in the test settings.
    assert new_client().get("/v1/auth/google/login").status_code == 404
    assert new_client().get("/v1/auth/github/login").json()["code"] == "unknown_provider"


def test_sso_rate_limit(idp, monkeypatch, settings):
    monkeypatch.setattr(settings, "sso_rate_per_ip", "2/minute")
    client = new_client()
    assert [client.get("/v1/auth/google/login").status_code for _ in range(3)] == [302, 302, 429]


def test_disabled_user_cannot_sign_in(idp):
    client = new_client()
    assert sso(client, idp.google, google()).status_code == 303
    with session_scope() as db:
        db.execute(User.__table__.update().values(status="disabled"))
    assert client.get("/v1/auth/me").status_code == 401
    r = sso(new_client(), idp.google, google())
    assert r.status_code == 403 and r.json()["code"] == "account_disabled"

