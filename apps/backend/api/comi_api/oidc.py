"""OpenID Connect sign-in (Google, Microsoft Entra ID "common").

Libraries: Authlib's ``OAuth2Client`` (on httpx2) builds the authorization
request with PKCE S256 and exchanges the code; joserfc verifies the ID
token. Nothing here implements cryptography.

ID token checks: RS256 signature against the provider's JWKS (refetched
once for an unknown ``kid``), ``iss``, ``aud`` (plus ``azp`` when there are
several audiences), ``exp``/``iat`` with 60 s leeway, ``sub``, and the
``nonce`` bound to the browser's flow cookie.

Microsoft's multi-tenant metadata publishes the issuer as a template
(``https://login.microsoftonline.com/{tenantid}/v2.0``); the expected issuer
is derived from the token's ``tid`` claim, which must be a GUID.

Verified email:
* Google: ``email_verified`` is true.
* Microsoft: Entra ID does not assert verification in ``email`` by default
  (the "nOAuth" problem), so the email is trusted only for personal
  Microsoft accounts (consumer tenant) or when the ``xms_edov`` optional
  claim says the domain owner verified it.
"""

from __future__ import annotations

import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx2
from authlib.common.security import generate_token
from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.httpx_client import OAuth2Client
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet
from joserfc.jws import extract_compact

from comi_core.settings import Settings, get_settings
from comi_api.security import normalize_email

MSA_CONSUMER_TENANT = "9188040d-6c67-4c5b-b112-36a304b66dad"
METADATA_TTL_S = 3600
LEEWAY_S = 60
ALGORITHMS = ["RS256"]
TENANT_PLACEHOLDER = "{tenantid}"


class OIDCError(Exception):
    def __init__(self, code: str, message: str, status: int = 401) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _truthy(value: Any) -> bool:
    return value is True or (isinstance(value, str) and value.lower() in ("true", "1")) or value == 1


def google_email_verified(claims: dict[str, Any]) -> bool:
    return _truthy(claims.get("email_verified"))


def microsoft_email_verified(claims: dict[str, Any]) -> bool:
    return claims.get("tid") == MSA_CONSUMER_TENANT or _truthy(claims.get("xms_edov"))


@dataclass
class ProviderSpec:
    name: str
    client_id: str
    client_secret: str
    metadata_url: str
    email_verified: Callable[[dict[str, Any]], bool]
    scope: str = "openid email profile"
    extra_issuers: tuple[str, ...] = ()


@dataclass(frozen=True)
class VerifiedIdentity:
    provider: str
    subject: str
    email: str | None
    email_verified: bool
    name: str | None


@dataclass
class OIDCProvider:
    spec: ProviderSpec
    transport: Any = None  # httpx2 transport override (tests)
    clock: Callable[[], float] = time.time
    _meta: dict[str, Any] | None = field(default=None, repr=False)
    _meta_at: float = 0.0
    _jwks: KeySet | None = field(default=None, repr=False)
    _jwks_at: float = 0.0

    @property
    def name(self) -> str:
        return self.spec.name

    def _get_json(self, url: str) -> dict[str, Any]:
        _require_https(url)
        try:
            with httpx2.Client(transport=self.transport, timeout=10.0, follow_redirects=False) as client:
                resp = client.get(url, headers={"accept": "application/json"})
                resp.raise_for_status()
                data = resp.json()
        except (httpx2.HTTPError, ValueError) as exc:
            raise OIDCError("provider_unavailable", f"could not load {url}: {exc}", 502) from exc
        if not isinstance(data, dict):
            raise OIDCError("provider_unavailable", f"unexpected document at {url}", 502)
        return data

    def metadata(self) -> dict[str, Any]:
        if self._meta is None or self.clock() - self._meta_at > METADATA_TTL_S:
            meta = self._get_json(self.spec.metadata_url)
            for key in ("issuer", "authorization_endpoint", "token_endpoint", "jwks_uri"):
                if not isinstance(meta.get(key), str):
                    raise OIDCError("provider_unavailable", f"metadata lacks {key}", 502)
            for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
                _require_https(meta[key])
            self._meta, self._meta_at = meta, self.clock()
        return self._meta

    def jwks(self, refresh: bool = False) -> KeySet:
        if refresh or self._jwks is None or self.clock() - self._jwks_at > METADATA_TTL_S:
            try:
                self._jwks = KeySet.import_key_set(self._get_json(self.metadata()["jwks_uri"]))  # type: ignore[arg-type]
            except JoseError as exc:
                raise OIDCError("provider_unavailable", f"invalid JWKS: {exc}", 502) from exc
            self._jwks_at = self.clock()
        return self._jwks

    def _client(self, redirect_uri: str) -> OAuth2Client:
        return OAuth2Client(
            client_id=self.spec.client_id, client_secret=self.spec.client_secret,
            token_endpoint_auth_method="client_secret_post", scope=self.spec.scope,
            redirect_uri=redirect_uri, code_challenge_method="S256",
            transport=self.transport, timeout=10.0, follow_redirects=False,
        )

    def begin(self, redirect_uri: str) -> tuple[str, dict[str, str]]:
        """Return (authorization URL, flow secrets to bind to the browser)."""
        flow = {"state": generate_token(32), "nonce": generate_token(32), "verifier": generate_token(64)}
        with self._client(redirect_uri) as client:
            url, _ = client.create_authorization_url(
                self.metadata()["authorization_endpoint"], state=flow["state"], nonce=flow["nonce"],
                code_verifier=flow["verifier"],
            )
        return url, flow

    def exchange(self, redirect_uri: str, code: str, verifier: str) -> dict[str, Any]:
        try:
            with self._client(redirect_uri) as client:
                token = client.fetch_token(
                    self.metadata()["token_endpoint"], grant_type="authorization_code", code=code,
                    code_verifier=verifier,
                )
        except OAuthError as exc:
            raise OIDCError("token_exchange_failed", f"provider rejected the code: {exc.error}") from exc
        except httpx2.HTTPError as exc:
            raise OIDCError("provider_unavailable", f"token endpoint unreachable: {exc}", 502) from exc
        return dict(token)

    def verify_id_token(self, id_token: str, nonce: str) -> dict[str, Any]:
        try:
            kid = extract_compact(id_token.encode()).headers().get("kid")
        except (JoseError, ValueError) as exc:
            raise OIDCError("invalid_id_token", "malformed ID token") from exc
        keys = self.jwks()
        if kid is not None and not any(k.kid == kid for k in keys.keys):
            keys = self.jwks(refresh=True)  # provider key rotation
        try:
            token = jwt.decode(id_token, keys, algorithms=ALGORITHMS)
        except JoseError as exc:
            raise OIDCError("invalid_id_token", f"ID token signature rejected: {exc.error}") from exc
        claims = dict(token.claims)
        issuers = [self._expected_issuer(claims), *self.spec.extra_issuers]
        registry = jwt.JWTClaimsRegistry(
            now=lambda: int(self.clock()), leeway=LEEWAY_S,
            iss={"essential": True, "values": issuers},
            aud={"essential": True, "value": self.spec.client_id},
            sub={"essential": True},
            exp={"essential": True},
            iat={"essential": True},
            nonce={"essential": True, "value": nonce},
        )
        try:
            registry.validate(claims)
        except JoseError as exc:
            raise OIDCError("invalid_id_token", f"ID token rejected: {exc.error} {exc.description or ''}".strip()) from exc
        aud = claims["aud"]
        if isinstance(aud, list) and len(aud) > 1 and claims.get("azp") != self.spec.client_id:
            raise OIDCError("invalid_id_token", "ID token rejected: azp does not match client")
        return claims

    def _expected_issuer(self, claims: dict[str, Any]) -> str:
        issuer = self.metadata()["issuer"]
        if TENANT_PLACEHOLDER not in issuer:
            return issuer
        tid = claims.get("tid")
        try:
            uuid.UUID(str(tid))
        except ValueError as exc:
            raise OIDCError("invalid_id_token", "ID token rejected: missing or invalid tid") from exc
        return issuer.replace(TENANT_PLACEHOLDER, str(tid))

    def identity(self, claims: dict[str, Any]) -> VerifiedIdentity:
        email = claims.get("email")
        email = normalize_email(email) if isinstance(email, str) and "@" in email else None
        return VerifiedIdentity(
            provider=self.name, subject=str(claims["sub"]), email=email,
            email_verified=bool(email) and self.spec.email_verified(claims),
            name=claims.get("name") if isinstance(claims.get("name"), str) else None,
        )


def _require_https(url: str) -> None:
    if not re.match(r"^https://", url):
        raise OIDCError("provider_unavailable", f"refusing non-HTTPS provider endpoint {url}", 502)


class OIDCRegistry:
    def __init__(self, specs: list[ProviderSpec], transport: Any = None,
                 clock: Callable[[], float] = time.time) -> None:
        self._providers = {s.name: OIDCProvider(s, transport=transport, clock=clock) for s in specs}

    def get(self, name: str) -> OIDCProvider | None:
        return self._providers.get(name)

    @property
    def names(self) -> list[str]:
        return sorted(self._providers)

    @classmethod
    def from_settings(cls, settings: Settings, transport: Any = None) -> "OIDCRegistry":
        specs = []
        if settings.oidc_google_client_id and settings.oidc_google_client_secret:
            specs.append(ProviderSpec(
                "google", settings.oidc_google_client_id, settings.oidc_google_client_secret,
                settings.oidc_google_metadata_url, google_email_verified,
                extra_issuers=("accounts.google.com",),
            ))
        if settings.oidc_microsoft_client_id and settings.oidc_microsoft_client_secret:
            specs.append(ProviderSpec(
                "microsoft", settings.oidc_microsoft_client_id, settings.oidc_microsoft_client_secret,
                settings.oidc_microsoft_metadata_url, microsoft_email_verified,
            ))
        return cls(specs, transport=transport)


_registry: OIDCRegistry | None = None


def get_oidc() -> OIDCRegistry:
    """FastAPI dependency (override in tests)."""
    global _registry
    if _registry is None:
        _registry = OIDCRegistry.from_settings(get_settings())
    return _registry
