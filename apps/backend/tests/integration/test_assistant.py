"""The optional Analyze-page assistant: off without a key, tenant-scoped tools,
the analyze tool's results for the plan cards, and model errors as API errors.

The model is replaced by a fake that runs the tools it is given, so these
tests exercise the real tools against the real API handlers."""

from __future__ import annotations

import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from comi_api.routes import assistant

from .api_helpers import add_member, create_org, new_client, register


class FakeRunner:
    def __init__(self, calls, params):
        self.calls, self.params = calls, params

    def until_done(self):
        tools = {t.name: t for t in self.params["tools"]}
        outputs = [tools[name].call(args) for name, args in self.calls]
        text = "\n".join(str(o) for o in outputs) or "Nothing to look up."
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)])


class FakeClient:
    """Stands in for anthropic.Anthropic: records the request, runs the scripted tool calls."""

    def __init__(self, calls=(), error: Exception | None = None):
        self.calls, self.error, self.requests = list(calls), error, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(tool_runner=self._runner))

    def _runner(self, **params):
        self.requests.append(params)
        if self.error:
            raise self.error
        return FakeRunner(self.calls, params)


@pytest.fixture
def model(api, monkeypatch):
    monkeypatch.setattr(api, "anthropic_api_key", "test-key")

    def use(client: FakeClient) -> FakeClient:
        monkeypatch.setattr(assistant, "_client", lambda _key: client)
        return client
    return use


def _ask(user, org, text="What do we track?"):
    return user.post(f"/v1/orgs/{org}/assistant/messages", json={"messages": [{"role": "user", "content": text}]})


def _org_with_competitor(name: str, website: str):
    owner = register(label=f"owner-{name}")
    org = create_org(owner, name=f"{name} Corp", seats=3)
    r = owner.post(f"/v1/orgs/{org}/competitors", json={"name": name, "website": website})
    assert r.status_code == 201, r.text
    return owner, org


def test_off_without_a_key(api):
    owner, org = _org_with_competitor("Acme", "https://acme.example")
    assert owner.get(f"/v1/orgs/{org}/assistant").json() == {"enabled": False}
    r = _ask(owner, org)
    assert r.status_code == 404 and r.json()["code"] == "assistant_disabled"


def test_tools_only_see_the_callers_workspace(model):
    owner, org = _org_with_competitor("Acme", "https://acme.example")
    _other_owner, _other = _org_with_competitor("Globex", "https://globex.example")
    viewer = add_member(owner, org, "viewer")
    fake = model(FakeClient(calls=[("list_competitors", {}), ("list_watches", {}), ("summarize_changes", {"days": 7})]))

    r = _ask(viewer, org)
    body = r.json()
    assert r.status_code == 200, body
    assert "Acme" in body["reply"] and "Globex" not in body["reply"]
    assert body["used_tools"] == ["list_competitors", "list_watches", "summarize_changes"]
    assert body["analyses"] == []

    sent = fake.requests[0]
    assert sent["system"] == assistant.SYSTEM_PROMPT  # frozen, so it stays cacheable
    assert sent["messages"][0] == {"role": "user", "content": "What do we track?"}
    assert sent["messages"][-1]["role"] == "system" and org in sent["messages"][-1]["content"]
    assert sent["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in sent["betas"]


def test_unknown_competitor_filter_says_so(model):
    owner, org = _org_with_competitor("Acme", "https://acme.example")
    model(FakeClient(calls=[("list_changes", {"competitor": "Globex"})]))
    reply = _ask(owner, org).json()["reply"]
    assert json.loads(reply)["changes"] == [] and "Globex" in json.loads(reply)["note"]


def test_analyze_tool_returns_plan_cards(model):
    owner, org = _org_with_competitor("Acme", "https://acme.example")
    model(FakeClient(calls=[("analyze_pricing", {"input": "Pro\n$29 / month\nTeam\n$49 / month"})]))
    body = _ask(owner, org, "Analyze this pricing").json()
    assert [p["name"] for p in body["analyses"][0]["plans"]] == ["Pro", "Team"]
    assert body["used_tools"] == ["analyze_pricing"]


def test_outsiders_and_signed_out_are_refused(model):
    _owner, org = _org_with_competitor("Acme", "https://acme.example")
    model(FakeClient())
    assert _ask(register(label="outsider"), org).status_code == 404
    r = new_client().post(f"/v1/orgs/{org}/assistant/messages", json={"messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 401


def test_conversation_must_end_with_the_user(model):
    owner, org = _org_with_competitor("Acme", "https://acme.example")
    model(FakeClient())
    r = owner.post(f"/v1/orgs/{org}/assistant/messages", json={"messages": [
        {"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]})
    assert r.status_code == 422


def test_model_outage_is_a_503(model):
    owner, org = _org_with_competitor("Acme", "https://acme.example")
    model(FakeClient(error=anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com"))))
    r = _ask(owner, org)
    assert r.status_code == 503 and r.json()["code"] == "assistant_unavailable"


def test_rate_limited_per_organization(model, api, monkeypatch):
    monkeypatch.setattr(api, "assistant_rate_per_org", "1/hour")
    owner, org = _org_with_competitor("Acme", "https://acme.example")
    model(FakeClient())
    assert _ask(owner, org).status_code == 200
    r = _ask(owner, org)
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"
