"""The default model (ADR 0046): what a bot without a model of its own uses. First the rule on its own,
then through the API and in real runs with nothing set up but what each test says."""

import logging
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import select, update

from src.main import create_app
from src.model_providers import ModelInfo
from src.models import Bot, Message, ProviderCredential, Run
from src.models.desktop import LocalAgentModel
from src.services.default_model import Choices, DefaultModel, decide
from src.services.provider_service import ProviderAccess, server_keys_notice
from tests.account.test_member_keys import _team
from tests.account.test_members import _sign_in
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client
from tests.local_agents.desktops import agent, link, ready_desktop, report

CLAUDE_CODE = LocalAgentModel("claude-code", "default")


def _key(kind: str, *, provider_id: str | None = None, working: bool = True) -> ProviderAccess:
    return ProviderAccess(provider_id or kind, kind, kind.title(), "test-key-not-real", working=working)  # type: ignore[arg-type]


async def _decide(lists: dict[str, Sequence[ModelInfo]] | None = None, **choices: Any) -> DefaultModel | None:
    """`lists`: what each provider answers; one that isn't there can't be read just now."""

    def known_models(key: ProviderAccess) -> Sequence[ModelInfo] | None:
        return (lists or {}).get(key.provider_id)

    async def models_of(key: ProviderAccess) -> Sequence[ModelInfo] | None:
        return known_models(key)

    return await decide(Choices(**choices), models_of, known_models)


# The rule


async def test_the_organizations_choice_comes_first() -> None:
    found = await _decide(
        {"groq": [ModelInfo("fast-1", "Fast One")]},
        chosen=["groq:fast-1", "anthropic:claude-opus-5-5"],
        keys=[_key("anthropic"), _key("groq")],
    )
    assert found == DefaultModel("groq:fast-1", "Fast One", "organization")


async def test_a_chosen_model_never_waits_for_the_providers_list() -> None:
    async def ask(key: ProviderAccess) -> Sequence[ModelInfo] | None:
        raise AssertionError(f"asked {key.provider_id}")

    found = await decide(Choices(chosen=["groq:fast-1"], keys=[_key("groq")]), ask, lambda _: None)
    assert found == DefaultModel("groq:fast-1", "fast-1", "organization")


async def test_a_choice_whose_key_is_gone_gives_way_to_a_provider_that_has_one() -> None:
    found = await _decide(
        {"gemini": [ModelInfo("gemini-helium", "Gemini Helium")]}, chosen=["openai:gpt-6.2-sol"], keys=[_key("gemini")]
    )
    assert found == DefaultModel("gemini:gemini-helium", "Gemini Helium", "picked")


async def test_the_pick_follows_the_order_whatever_was_connected_first() -> None:
    keys = [_key("custom", provider_id="custom-1"), _key("groq"), _key("openai"), _key("anthropic")]
    found = await _decide(keys=keys)
    assert found and found.id.startswith("anthropic:")


async def test_a_key_that_stopped_working_is_the_last_to_be_picked() -> None:
    found = await _decide(keys=[_key("anthropic", working=False), _key("groq")])
    assert found and found.id.startswith("groq:")
    only_one = await _decide(keys=[_key("anthropic", working=False)])
    assert only_one and only_one.id.startswith("anthropic:")


async def test_a_provider_with_no_models_is_passed_over() -> None:
    found = await _decide({"custom-1": [ModelInfo("llama", "Llama")]}, keys=[_key("custom", provider_id="custom-1")])
    assert found == DefaultModel("custom-1:llama", "Llama", "picked")
    assert await _decide({"custom-1": []}, keys=[_key("custom", provider_id="custom-1")]) is None


async def test_the_persons_own_key_serves_when_the_organization_has_none() -> None:
    found = await _decide(own_keys=[_key("anthropic")], keys=[_key("groq")])
    assert found and found.id.startswith("groq:")  # the shared key first: everyone gets the same model
    alone = await _decide(own_keys=[_key("anthropic")])
    assert alone and alone.id.startswith("anthropic:")


async def test_their_own_plan_is_used_only_when_there_is_no_key_at_all() -> None:
    assert await _decide(plans=[CLAUDE_CODE]) == DefaultModel("desktop:claude-code/default", "Claude Code", "your_plan")
    with_key = await _decide(own_keys=[_key("openai")], plans=[CLAUDE_CODE])
    assert with_key and with_key.id.startswith("openai:")


async def test_a_key_that_cant_be_read_never_gives_way_to_a_plan() -> None:
    assert await _decide(plans=[CLAUDE_CODE], unreadable="Anthropic: its saved key can't be read") is None
    another = await _decide(keys=[_key("groq")], unreadable="Anthropic: its saved key can't be read")
    assert another and another.id.startswith("groq:")


async def test_a_ready_agent_nobody_chose_is_never_picked_unless_its_on_a_plan() -> None:
    assert await _decide(agents=[CLAUDE_CODE]) is None


async def test_a_chosen_local_agent_serves_only_people_who_have_it() -> None:
    chosen = ["desktop:claude-code/opus"]
    mine = await _decide(chosen=chosen, keys=[_key("groq")], agents=[CLAUDE_CODE])
    assert mine == DefaultModel("desktop:claude-code/opus", "Claude Code · opus", "organization")
    theirs = await _decide(chosen=chosen, keys=[_key("groq")])
    assert theirs and theirs.id.startswith("groq:")


async def test_nothing_connected_is_no_default() -> None:
    assert await _decide() is None
    assert await _decide(chosen=["anthropic:claude-sonnet-5-6"]) is None


# Through the API, on a server without the stand-in model


@dataclass
class World:
    app: FastAPI
    client: httpx.AsyncClient
    org: str  # "/api/v1/orgs/<id>"
    bot_id: str
    providers: FakeProviders

    async def ask(self, text: str = "Hello") -> Run:
        """The signed-in member asks the bot in a direct message: the run, when it has ended or paused."""
        thread = (await self.client.post(f"{self.org}/threads/dm", json={"botId": self.bot_id})).json()
        sent = await self.client.post(f"{self.org}/threads/{thread['id']}/messages", json={"text": text})
        assert sent.status_code == 201, sent.text
        await self.app.state.runs.wait_until_idle()
        async with self.app.state.sessionmaker() as db:
            run: Run | None = await db.get(Run, uuid.UUID(sent.json()["runIds"][0]))
        assert run is not None
        return run

    async def default(self) -> dict[str, Any] | None:
        listed = await self.client.get(f"{self.org}/models")
        assert listed.status_code == 200, listed.text
        default: dict[str, Any] | None = listed.json()["default"]
        return default

    async def connect_groq(self, path: str = "providers") -> None:
        self.providers.answer("api.groq.com", handler=_groq)
        saved = await self.client.put(f"{self.org}/{path}/groq", json={"apiKey": "test-groq-key-not-real-1234"})
        assert saved.status_code == 200, saved.text


def _groq(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/models"):
        return httpx.Response(200, json={"data": [{"id": "openai/gpt-oss-120b"}, {"id": "llama-3.3-70b-versatile"}]})
    return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "Hi"}}]})


@pytest.fixture
async def world(providers: FakeProviders) -> AsyncIterator[World]:
    """Ali owns the organization, Sara is a member; their bot has no model of its own. Ali is signed in."""
    settings = TEST_SETTINGS.model_copy(update={"stand_in_model": False})
    async with api_client(settings, providers) as (app, client):
        app.state.runs.enabled = True
        org, _, _ = await _team(client)
        await _sign_in(client, "ali@acme.dev")
        bot = await client.post(f"{org}/bots", json={"name": "Scout"})
        assert bot.status_code == 201, bot.text
        yield World(app, client, org, bot.json()["id"], providers)


async def test_with_nothing_connected_a_run_fails_at_once_and_says_what_to_do(world: World) -> None:
    assert await world.default() is None
    run = await world.ask()
    assert (run.status, run.error_code) == ("failed", "no_model")
    assert run.error == (
        "This bot has no AI model to use yet. Add an API key in Settings → Models & keys, or use a plan you "
        "already have, like Claude Code or Codex, with the BotDesk desktop app."
    )


async def test_a_bots_own_model_without_a_key_names_the_provider(world: World) -> None:
    async with world.app.state.sessionmaker() as db:
        await db.execute(update(Bot).values(model_id="openai:gpt-6.2-sol"))
        await db.commit()
    run = await world.ask()
    assert (run.status, run.error_code) == ("failed", "no_model")
    assert run.error and run.error.startswith("This bot's model needs a key for OpenAI")


async def test_the_model_list_says_what_the_default_is_today(world: World) -> None:
    await world.connect_groq()
    assert await world.default() == {
        "id": "groq:openai/gpt-oss-120b",
        "name": "openai/gpt-oss-120b",
        "source": "picked",
    }

    chosen = await world.client.patch(world.org, json={"defaultModelId": "groq:llama-3.3-70b-versatile"})
    assert (chosen.status_code, chosen.json()["defaultModelId"]) == (200, "groq:llama-3.3-70b-versatile")
    default = await world.default()
    assert default and (default["id"], default["source"]) == ("groq:llama-3.3-70b-versatile", "organization")

    renamed = await world.client.patch(world.org, json={"name": "Acme Two"})
    assert renamed.json()["defaultModelId"] == "groq:llama-3.3-70b-versatile"  # left out: kept
    cleared = await world.client.patch(world.org, json={"defaultModelId": None})
    assert cleared.json()["defaultModelId"] is None


async def test_only_admins_choose_the_default_and_only_a_model_everyone_can_use(world: World) -> None:
    unconnected = await world.client.patch(world.org, json={"defaultModelId": "openai:gpt-6.2-sol"})
    assert unconnected.status_code == 400
    await world.connect_groq("me/providers")  # Ali's own key doesn't serve the others
    only_mine = await world.client.patch(world.org, json={"defaultModelId": "groq:openai/gpt-oss-120b"})
    assert only_mine.status_code == 400

    await _sign_in(world.client, "sara@acme.dev")
    member = await world.client.patch(world.org, json={"defaultModelId": None})
    assert member.status_code == 403


async def test_without_a_key_a_run_goes_to_the_askers_own_plan(world: World) -> None:
    await ready_desktop(world.client)
    default = await world.default()
    assert default == {"id": "desktop:claude-code/default", "name": "Claude Code", "source": "your_plan"}
    assert (await world.ask()).status == "waiting_desktop"

    # Sara has no plan linked, and Ali's never serves her.
    await _sign_in(world.client, "sara@acme.dev")
    assert await world.default() is None
    assert (await world.ask()).error_code == "no_model"


async def test_a_local_agent_as_the_organizations_default_leaves_the_key_to_those_without_it(world: World) -> None:
    await ready_desktop(world.client)
    await world.connect_groq()
    default = await world.default()
    assert default and default["id"] == "groq:openai/gpt-oss-120b"  # a plan is never used by itself beside a key

    chosen = await world.client.patch(world.org, json={"defaultModelId": "desktop:claude-code/default"})
    assert chosen.status_code == 200, chosen.text
    default = await world.default()
    assert default == {"id": "desktop:claude-code/default", "name": "Claude Code", "source": "organization"}

    await _sign_in(world.client, "sara@acme.dev")
    default = await world.default()
    assert default and default["id"] == "groq:openai/gpt-oss-120b"


async def _call_webhook(world: World) -> Run:
    """Something outside calls one of the bot's webhooks: the run it starts, for whoever added it."""
    created = await world.client.post(
        f"{world.org}/bots/{world.bot_id}/webhooks", json={"name": "Deploys", "instructions": "Say what happened."}
    )
    assert created.status_code == 201, created.text
    path = created.json()["url"].removeprefix("http://localhost:8000")
    assert (await world.client.post(path, json={"status": "failed"})).status_code == 202
    await world.app.state.runs.wait_until_idle()
    async with world.app.state.sessionmaker() as db:
        run: Run | None = await db.scalar(select(Run).order_by(Run.created_at.desc()).limit(1))
    assert run is not None
    return run


async def test_a_plan_nobody_chose_never_starts_for_a_webhook(world: World) -> None:
    await ready_desktop(world.client)
    run = await _call_webhook(world)
    assert (run.status, run.error_code) == ("failed", "no_model")
    assert run.error and "starts your AI plan by itself only for a message you write" in run.error

    chosen = await world.client.patch(world.org, json={"defaultModelId": "desktop:claude-code/default"})
    assert chosen.status_code == 200, chosen.text
    assert (await _call_webhook(world)).status == "waiting_desktop"


async def test_a_plan_nobody_chose_never_starts_in_a_chat_that_read_outside_text(world: World) -> None:
    await world.ask()  # nothing connected: it fails, but the chat is there
    async with world.app.state.sessionmaker() as db:
        earlier = (await db.scalars(select(Run))).one()
        reply = Message(
            org_id=earlier.org_id,
            thread_id=earlier.thread_id,
            author_type="bot",
            author_id=earlier.bot_id,
            parts=[{"type": "text", "text": "The page says hello"}],
        )
        db.add(reply)
        await db.flush()
        earlier.tainted, earlier.reply_message_id = True, reply.id
        await db.commit()
    await ready_desktop(world.client)
    run = await world.ask()
    assert (run.status, run.error_code, run.tainted) == ("failed", "no_model", True)


async def test_a_saved_key_that_cant_be_read_is_what_the_run_says(world: World) -> None:
    await world.connect_groq()
    await ready_desktop(world.client)
    async with world.app.state.sessionmaker() as db:
        await db.execute(update(ProviderCredential).values(encrypted_key="saved-under-another-secret-key"))
        await db.commit()
    assert await world.default() is None
    run = await world.ask()
    assert (run.status, run.error_code) == ("failed", "provider_key_invalid")
    assert run.error and run.error.startswith("Groq: its saved key can't be read")


async def test_an_agent_that_bills_an_api_key_isnt_spent_without_being_chosen(world: World) -> None:
    _, token = await link(world.client)
    await report(world.client, token, {**agent(), "usesApiKey": True})
    assert await world.default() is None
    await report(world.client, token, {**agent(), "usesApiKey": True}, agent("codex", name="Codex"))
    default = await world.default()
    assert default and default["id"] == "desktop:codex/default"

    chosen = await world.client.patch(world.org, json={"defaultModelId": "desktop:claude-code/default"})
    assert chosen.status_code == 200, chosen.text
    default = await world.default()
    assert default == {"id": "desktop:claude-code/default", "name": "Claude Code", "source": "organization"}
    assert (await world.ask()).status == "waiting_desktop"


def test_the_notice_says_that_memory_still_uses_the_servers_openai_key() -> None:
    key = SecretStr("test-openai-key-not-real-1234")
    notice = server_keys_notice(TEST_SETTINGS.model_copy(update={"openai_api_key": key, "memory_enabled": True}))
    assert notice and "with MEMORY_ENABLED=true, every organization's memory uses OPENAI_API_KEY" in notice


async def test_the_server_doesnt_lend_its_keys_unless_told_to(
    providers: FakeProviders, caplog: pytest.LogCaptureFixture
) -> None:
    has_key = TEST_SETTINGS.model_copy(update={"groq_api_key": SecretStr("test-groq-key-not-real-1234")})
    with caplog.at_level(logging.WARNING):
        create_app(has_key)
    assert "GROQ_API_KEY set on this server, but bots can't answer with it" in caplog.text
    assert "LEND_SERVER_KEYS=true" in caplog.text and "MEMORY_ENABLED" not in caplog.text
    assert "not-real" not in caplog.text

    async with api_client(has_key, providers) as (_, client):
        org, _, _ = await _team(client)
        assert (await client.get(f"{org}/models")).json()["default"] is None
        assert not any(p["connected"] for p in (await client.get(f"{org}/providers")).json())

    caplog.clear()
    lends = has_key.model_copy(update={"lend_server_keys": True})
    with caplog.at_level(logging.WARNING):
        create_app(lends)
    assert "LEND_SERVER_KEYS" not in caplog.text
    providers.answer("api.groq.com", handler=_groq)
    async with api_client(lends, providers) as (_, client):
        org, _, _ = await _team(client)
        assert (await client.get(f"{org}/models")).json()["default"]["id"] == "groq:openai/gpt-oss-120b"
