"""In-process mock OpenID provider served through an httpx2.MockTransport.

Implements discovery, JWKS and a token endpoint that enforces PKCE (S256),
client authentication, redirect_uri and single-use codes. Tests "log in"
at the provider by calling ``authorize`` with the claims to put in the ID
token, plus optional overrides to forge bad tokens.
"""

from __future__ import annotations

import base64
import hashlib
import time
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx2
from joserfc import jwt
from joserfc.jwk import KeySet, RSAKey

from comi_api.oidc import (
    OIDCRegistry, ProviderSpec, google_email_verified, microsoft_email_verified,
)

MS_TEMPLATE = "https://login.microsoftonline.test/{tenantid}/v2.0"


@dataclass
class Grant:
    params: dict[str, str]
    claims: dict[str, Any]
    overrides: dict[str, Any]
    sign_with: RSAKey | None


@dataclass
class MockIdP:
    name: str
    host: str
    issuer: str
    client_id: str = "client-123"
    client_secret: str = "secret-456"
    key: RSAKey = field(default_factory=lambda: RSAKey.generate_key(2048, parameters={"kid": "k1"}))
    grants: dict[str, Grant] = field(default_factory=dict)
    token_requests: list[dict[str, str]] = field(default_factory=list)

    @property
    def base(self) -> str:
        return f"https://{self.host}"

    def metadata(self) -> dict[str, Any]:
        return {
            "issuer": self.issuer,
            "authorization_endpoint": f"{self.base}/authorize",
            "token_endpoint": f"{self.base}/token",
            "jwks_uri": f"{self.base}/jwks",
        }

    def spec(self) -> ProviderSpec:
        rule = microsoft_email_verified if self.name == "microsoft" else google_email_verified
        return ProviderSpec(self.name, self.client_id, self.client_secret,
                            f"{self.base}/.well-known/openid-configuration", rule)

    def authorize(self, authorize_url: str, claims: dict[str, Any], *, overrides: dict[str, Any] | None = None,
                  sign_with: RSAKey | None = None) -> str:
        """The user approves at the provider; returns the authorization code."""
        q = {k: v[-1] for k, v in parse_qs(urlsplit(authorize_url).query).items()}
        assert q["response_type"] == "code" and q["client_id"] == self.client_id
        assert q["code_challenge_method"] == "S256" and q["code_challenge"] and q["nonce"] and q["state"]
        code = uuid.uuid4().hex
        self.grants[code] = Grant(q, claims, overrides or {}, sign_with)
        return code

    def id_token(self, grant: Grant) -> str:
        now = int(time.time())
        claims = {
            "iss": self.issuer.replace("{tenantid}", str(grant.claims.get("tid", ""))),
            "aud": self.client_id, "iat": now, "exp": now + 600, "nonce": grant.params["nonce"],
            **grant.claims, **grant.overrides,
        }
        claims = {k: v for k, v in claims.items() if v is not None}
        key = grant.sign_with or self.key
        return jwt.encode({"alg": "RS256", "kid": key.kid}, claims, key)

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if path == "/.well-known/openid-configuration":
            return httpx2.Response(200, json=self.metadata())
        if path == "/jwks":
            return httpx2.Response(200, json=KeySet([self.key]).as_dict(private=False))
        if path == "/token" and request.method == "POST":
            form = {k: v[-1] for k, v in parse_qs(request.content.decode()).items()}
            self.token_requests.append(form)
            grant = self.grants.pop(form.get("code", ""), None)
            if (grant is None or form.get("client_id") != self.client_id
                    or form.get("client_secret") != self.client_secret
                    or form.get("redirect_uri") != grant.params["redirect_uri"]
                    or form.get("grant_type") != "authorization_code"):
                return httpx2.Response(400, json={"error": "invalid_grant"})
            verifier = form.get("code_verifier", "")
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            if challenge != grant.params["code_challenge"]:
                return httpx2.Response(400, json={"error": "invalid_grant", "error_description": "PKCE"})
            return httpx2.Response(200, json={"access_token": uuid.uuid4().hex, "token_type": "Bearer",
                                              "expires_in": 3600, "id_token": self.id_token(grant)})
        return httpx2.Response(404)


class MockProviders:
    def __init__(self) -> None:
        self.google = MockIdP("google", "accounts.google.test", "https://accounts.google.test")
        self.microsoft = MockIdP("microsoft", "login.microsoftonline.test", MS_TEMPLATE)
        self.transport = httpx2.MockTransport(self._route)

    def _route(self, request: httpx2.Request) -> httpx2.Response:
        for idp in (self.google, self.microsoft):
            if request.url.host == idp.host:
                return idp.handle(request)
        return httpx2.Response(404)

    def registry(self) -> OIDCRegistry:
        return OIDCRegistry([self.google.spec(), self.microsoft.spec()], transport=self.transport)
