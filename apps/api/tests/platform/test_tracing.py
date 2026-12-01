"""LangSmith tracing (ADR 0023): an organization's own key, checked live, sealed, and used to trace
its bots' runs. Owners and admins set it up; it's off until they do."""

import uuid
from typing import Any

import httpx
from fastapi import FastAPI
from langchain_core.tracers.langchain import LangChainTracer
from sqlalchemy import select

from src.models import TracingSetting
from src.services import tracing_service
from tests.account.test_member_keys import _team
from tests.account.test_members import _sign_in
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up

ORGS = "/api/v1/orgs"
KEY = "test-langsmith-key-not-real-0a1b2c3d4e"
EU_KEY = "test-langsmith-eu-key-not-real-eu11223344"


class FakeLangSmith:
    """LangSmith's /api/v1/sessions: works with `keys`, refuses anything else as LangSmith does."""

    def __init__(self, *keys: str) -> None:
        self.keys = set(keys)
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        assert request.url.path == "/api/v1/sessions"
        if request.headers.get("x-api-key") not in self.keys:
            return httpx.Response(401, json={"detail": "Invalid token"})
        return httpx.Response(200, json=[])


async def _org(client: httpx.AsyncClient) -> str:
    me = await sign_up(client)
    return f"{ORGS}/{me['organizations'][0]['id']}"


def _body(**changes: Any) -> dict[str, Any]:
    return {"apiKey": KEY, "region": "us", "project": "botdesk", "enabled": True, "hideContents": False, **changes}


async def test_off_until_someone_sets_it_up(client: httpx.AsyncClient) -> None:
    path = await _org(client)
    tracing = (await client.get(f"{path}/tracing")).json()
    assert tracing["provider"] is None
    assert tracing["enabled"] is False


async def test_an_owner_saves_a_key_that_langsmith_accepts_and_sees_only_its_last_4(
    client: httpx.AsyncClient, providers: FakeProviders
) -> None:
    langsmith = FakeLangSmith(KEY)
    providers.answer("api.smith.langchain.com", handler=langsmith)
    path = await _org(client)

    saved = await client.put(f"{path}/tracing", json=_body(project="BotDesk prod", workspaceId=None))
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["provider"] == "langsmith"
    assert body["keyHint"] == KEY[-4:]
    assert (body["region"], body["project"], body["enabled"]) == ("us", "BotDesk prod", True)
    assert body["projectUrl"] == "https://smith.langchain.com/projects"
    assert KEY not in saved.text
    assert langsmith.calls[0].url.params["limit"] == "1"
    assert KEY not in (await client.get(f"{path}/tracing")).text


async def test_a_key_langsmith_refuses_isnt_saved(client: httpx.AsyncClient, providers: FakeProviders) -> None:
    providers.answer("api.smith.langchain.com", handler=FakeLangSmith(KEY))
    path = await _org(client)
    refused = await client.put(f"{path}/tracing", json=_body(apiKey="test-wrong-key-000000000000"))
    assert refused.status_code == 400
    assert "didn't accept that key" in refused.json()["detail"]
    assert (await client.get(f"{path}/tracing")).json()["provider"] is None


async def test_changing_the_project_keeps_the_key_without_asking_langsmith_again(
    client: httpx.AsyncClient, providers: FakeProviders
) -> None:
    langsmith = FakeLangSmith(KEY)
    providers.answer("api.smith.langchain.com", handler=langsmith)
    path = await _org(client)
    await client.put(f"{path}/tracing", json=_body())

    changed = await client.put(
        f"{path}/tracing", json=_body(apiKey="", project="other", hideContents=True, enabled=False)
    )
    assert changed.status_code == 200, changed.text
    assert (changed.json()["project"], changed.json()["hideContents"], changed.json()["enabled"]) == (
        "other",
        True,
        False,
    )
    assert changed.json()["keyHint"] == KEY[-4:]
    assert len(langsmith.calls) == 1


async def test_a_new_region_needs_the_key_again_and_checks_it_there(
    client: httpx.AsyncClient, providers: FakeProviders
) -> None:
    providers.answer("api.smith.langchain.com", handler=FakeLangSmith(KEY))
    eu = FakeLangSmith(EU_KEY)
    providers.answer("eu.api.smith.langchain.com", handler=eu)
    path = await _org(client)
    await client.put(f"{path}/tracing", json=_body())

    moved = await client.put(f"{path}/tracing", json=_body(apiKey="", region="eu"))
    assert moved.status_code == 400
    assert moved.json()["detail"] == tracing_service.NEW_REGION_NEEDS_KEY

    moved = await client.put(f"{path}/tracing", json=_body(apiKey=EU_KEY, region="eu"))
    assert moved.status_code == 200, moved.text
    assert moved.json()["projectUrl"] == "https://eu.smith.langchain.com/projects"
    assert len(eu.calls) == 1


async def test_the_first_save_needs_a_key_and_a_sensible_project(client: httpx.AsyncClient) -> None:
    path = await _org(client)
    assert (await client.put(f"{path}/tracing", json=_body(apiKey=""))).json()["detail"] == tracing_service.NEEDS_KEY
    assert (await client.put(f"{path}/tracing", json=_body(project="<script>"))).status_code == 422


async def test_members_see_it_but_only_owners_and_admins_change_it(
    client: httpx.AsyncClient, providers: FakeProviders
) -> None:
    providers.answer("api.smith.langchain.com", handler=FakeLangSmith(KEY))
    path, _ali, _sara = await _team(client)  # Sara, a member, is signed in
    assert (await client.put(f"{path}/tracing", json=_body())).status_code == 403
    await _sign_in(client, "ali@acme.dev")
    assert (await client.put(f"{path}/tracing", json=_body())).status_code == 200
    await _sign_in(client, "sara@acme.dev")
    assert (await client.get(f"{path}/tracing")).json()["provider"] == "langsmith"
    assert (await client.delete(f"{path}/tracing")).status_code == 403
    await _sign_in(client, "ali@acme.dev")
    assert (await client.delete(f"{path}/tracing")).status_code == 204
    assert (await client.get(f"{path}/tracing")).json()["provider"] is None


async def _setup(app: FastAPI, http: httpx.AsyncClient, **changes: Any) -> uuid.UUID:
    me = await sign_up(http)
    org_id = uuid.UUID(me["organizations"][0]["id"])
    assert (await http.put(f"{ORGS}/{org_id}/tracing", json=_body(**changes))).status_code == 200
    return org_id


async def test_a_run_of_an_organization_with_tracing_gets_its_tracer_and_metadata(providers: FakeProviders) -> None:
    providers.answer("api.smith.langchain.com", handler=FakeLangSmith(KEY))
    async with api_client(TEST_SETTINGS, providers) as (app, http):
        org_id = await _setup(app, http, project="team-traces", hideContents=True)
        bot = (await http.post(f"{ORGS}/{org_id}/bots", json={"name": "Coder"})).json()
        thread_id, run_id = uuid.uuid4(), uuid.uuid4()
        tracers = app.state.runs.tracing

        config = await tracers.config_for(
            org_id=org_id, bot_id=uuid.UUID(bot["id"]), thread_id=thread_id, run_id=run_id
        )

        (tracer,) = config["callbacks"]
        assert isinstance(tracer, LangChainTracer)
        assert tracer.project_name == "team-traces"
        assert config["run_name"] == "Coder (BotDesk)"
        assert config["metadata"] == {
            "botdesk_run_id": str(run_id),
            "bot_id": bot["id"],
            "bot": "Coder",
            "org_id": str(org_id),
            "thread_id": str(thread_id),
        }
        assert tracer.client.api_url == "https://api.smith.langchain.com"
        assert tracer.client._hide_inputs is True  # Hide message contents
        # The same settings reuse one client.
        again = await tracers.config_for(org_id=org_id, bot_id=uuid.UUID(bot["id"]), thread_id=thread_id, run_id=run_id)
        assert again["callbacks"][0].client is tracer.client
        async with app.state.sessionmaker() as db:
            row = await db.scalar(select(TracingSetting).where(TracingSetting.org_id == org_id))
        assert row is not None and KEY not in row.encrypted_key  # sealed


async def test_no_tracer_when_tracing_is_off_or_not_set_up(providers: FakeProviders) -> None:
    providers.answer("api.smith.langchain.com", handler=FakeLangSmith(KEY))
    async with api_client(TEST_SETTINGS, providers) as (app, http):
        org_id = await _setup(app, http, enabled=False)
        ids = {"bot_id": uuid.uuid4(), "thread_id": uuid.uuid4(), "run_id": uuid.uuid4()}
        assert await app.state.runs.tracing.config_for(org_id=org_id, **ids) == {}
        assert await app.state.runs.tracing.config_for(org_id=uuid.uuid4(), **ids) == {}
