"""Try again (a run that failed or was stopped before it answered), in real runs on SQLite: the same message is
answered, nothing the run already did is done twice (when it would be, Try again says so instead), and a chat
opened later still says it wasn't answered."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field
from sqlalchemy import select, update

from src.core.database import utcnow
from src.models import Run, ToolExecution
from src.runtime.graph.build import build_graph
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.support.jobs import jobs_held
from tests.support.models import PlannedModel


class BreakingModel(PlannedModel):
    """Breaks on its call number `breaks_at` (counting from 0), once."""

    breaks_at: list[int] = Field(default_factory=list)

    def _respond(self, messages: list[BaseMessage]) -> tuple[str, dict[str, Any] | None]:
        if len(self.prompts) in self.breaks_at:
            self.breaks_at.clear()
            raise RuntimeError("The provider went away.")
        return super()._respond(messages)


@dataclass
class World:
    app: FastAPI
    client: httpx.AsyncClient
    model: BreakingModel
    org: str
    thread: str
    bot: str

    async def send(self, text: str) -> str:
        """Send a message and let its run end. Returns the run's id."""
        response = await self.client.post(f"{self.thread}/messages", json={"text": text})
        assert response.status_code == 201, response.text
        await self.app.state.runs.wait_until_idle()
        (run_id,) = response.json()["runIds"]
        return str(run_id)

    async def run(self, run_id: str) -> dict[str, Any]:
        found: dict[str, Any] = (await self.client.get(f"{self.org}/runs/{run_id}")).json()
        return found

    async def retry(self, run_id: str) -> httpx.Response:
        return await self.client.post(f"{self.org}/runs/{run_id}/retry")

    async def stopped(self, run_id: str, **values: Any) -> None:
        """As if Stop was pressed before its answer was saved."""
        ended = {"status": "cancelled", "reply_message_id": None, "finished_at": utcnow(), **values}
        async with self.app.state.sessionmaker() as db:
            await db.execute(update(Run).where(Run.id == uuid.UUID(run_id)).values(**ended))
            await db.commit()

    async def led_to(self, run_id: str, *tools: tuple[str, str]) -> str:
        """A run that this one started in the same chat (a teammate's task), with calls already made."""
        async with self.app.state.sessionmaker() as db:
            above = await db.get(Run, uuid.UUID(run_id))
            assert above is not None
            child = Run(
                org_id=above.org_id,
                bot_id=above.bot_id,
                thread_id=above.thread_id,
                parent_run_id=above.id,
                hop=above.hop + 1,
                requester_id=above.requester_id,
                status="succeeded",
                max_steps=5,
                max_seconds=60,
                created_at=utcnow(),
            )
            db.add(child)
            await db.flush()
            for tool, risk in tools:
                db.add(_call(child, tool, risk))
            await db.commit()
            return str(child.id)

    async def unanswered(self) -> list[dict[str, Any]]:
        listed: list[dict[str, Any]] = (await self.client.get(f"{self.thread}/runs?active=true")).json()["unanswered"]
        return listed

    async def texts(self) -> list[str]:
        messages = (await self.client.get(f"{self.thread}/messages")).json()
        return [p["text"] for m in messages for p in m["parts"] if p["type"] == "text"]


def _call(run: Run, tool: str, risk: str, status: str = "succeeded") -> ToolExecution:
    return ToolExecution(
        org_id=run.org_id,
        run_id=run.id,
        tool_call_id=f"call_{uuid.uuid4().hex[:12]}",
        tool_name=tool,
        status=status,
        risk=risk,
        args={},
        args_hash="",
        created_at=utcnow(),
    )


@pytest.fixture
async def world(providers: FakeProviders) -> AsyncIterator[World]:
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        model = BreakingModel()

        async def model_for(_org: uuid.UUID, _model: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            return model

        app.state.runs.enabled = True
        app.state.runs.model_for = model_for
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Sam", "securityLevel": "autonomous"})).json()
        thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        yield World(app, client, model, org, f"{org}/threads/{thread['id']}", bot["id"])


async def test_a_failed_reply_is_still_there_when_the_chat_is_opened_later(world: World) -> None:
    world.model.breaks_at = [0]
    run_id = await world.send("What time is it?")

    (failed,) = await world.unanswered()
    assert (failed["id"], failed["status"], failed["errorCode"]) == (run_id, "failed", None)
    assert failed["error"] and failed["triggerMessageId"] and failed["finishedAt"]


async def test_try_again_answers_the_same_message(world: World) -> None:
    world.model.breaks_at = [0]
    run_id = await world.send("What time is it?")

    again = await world.retry(run_id)
    assert again.status_code == 200, again.text
    assert again.json()["status"] == "queued"
    await world.app.state.runs.wait_until_idle()

    assert (await world.run(again.json()["id"]))["status"] == "succeeded"
    assert await world.texts() == ["What time is it?", "Done."]  # the message isn't sent twice
    assert await world.unanswered() == []


async def test_try_again_keeps_the_steps_already_taken(world: World) -> None:
    world.model.plan = [("demo__current_time", {}), ("demo__current_time", {})]
    world.model.breaks_at = [2]  # after both tools ran
    run_id = await world.send("Check the time twice")
    assert (await world.run(run_id))["status"] == "failed"

    assert (await world.retry(run_id)).json()["id"] == run_id
    await world.app.state.runs.wait_until_idle()

    assert (await world.run(run_id))["status"] == "succeeded"
    async with world.app.state.sessionmaker() as db:
        assert len(list(await db.scalars(select(ToolExecution)))) == 2  # neither ran again


async def test_pressing_twice_starts_it_once(world: World) -> None:
    world.model.breaks_at = [0]
    run_id = await world.send("What time is it?")
    async with jobs_held(world.app.state.runs):
        first, second = await world.retry(run_id), await world.retry(run_id)
    assert (first.status_code, second.status_code) == (200, 200)
    await world.app.state.runs.wait_until_idle()

    assert await world.texts() == ["What time is it?", "Done."]
    answered = await world.retry(run_id)
    assert answered.status_code == 409
    assert "answered" in answered.json()["detail"]


async def test_a_stopped_run_starts_afresh(world: World) -> None:
    run_id = await world.send("What time is it?")
    await world.stopped(run_id)
    (stopped,) = await world.unanswered()
    assert (stopped["id"], stopped["status"]) == (run_id, "cancelled")

    async with jobs_held(world.app.state.runs):
        again = (await world.retry(run_id)).json()
        assert again["id"] != run_id
        assert again["triggerMessageId"] == stopped["triggerMessageId"]
        assert (await world.retry(run_id)).json()["id"] == again["id"]  # pressed twice: the same new run
    await world.app.state.runs.wait_until_idle()
    assert (await world.run(again["id"]))["status"] == "succeeded"
    assert await world.unanswered() == []


SEND = ("demo__send_email", {"to": "sara@acme.dev", "subject": "Plan", "body": "Thursday."})


async def test_a_run_tried_again_stays_as_careful_as_it_was(world: World) -> None:
    """A webhook's run starts tainted: started afresh, it must not pass for one with a person's words only."""
    run_id = await world.send("What time is it?")
    await world.stopped(run_id, tainted=True, has_read=True)
    async with jobs_held(world.app.state.runs), world.app.state.sessionmaker() as db:
        again = uuid.UUID((await world.retry(run_id)).json()["id"])
        afresh = await db.get(Run, again)
    assert afresh is not None and afresh.id != uuid.UUID(run_id)
    assert (afresh.tainted, afresh.has_read) == (True, True)


async def test_a_stopped_run_that_sent_an_email_does_not_start_afresh(world: World) -> None:
    world.model.plan = [("demo__current_time", {}), SEND]
    run_id = await world.send("Send Sara the plan")
    await world.stopped(run_id)

    refused = await world.retry(run_id)
    assert refused.status_code == 409
    assert refused.json()["detail"] == "It already sent a pretend email. Say in the chat what's left to do."
    assert refused.json().get("code") != "send_instead"  # sending the message again would do it twice as well
    async with world.app.state.sessionmaker() as db:
        assert len(list(await db.scalars(select(Run)))) == 1


async def test_a_call_nobody_can_tell_about_is_not_repeated_either(world: World) -> None:
    run_id = await world.send("Send Sara the plan")
    async with world.app.state.sessionmaker() as db:
        run = await db.get(Run, uuid.UUID(run_id))
        db.add(_call(run, "demo.send_email", "external-send", status="started"))
        await db.commit()
    await world.stopped(run_id)
    assert (await world.retry(run_id)).json()["detail"] == (
        "Check this first, because it may have been done: sent a pretend email. Say in the chat what's left to do."
    )


async def test_what_a_local_agent_or_a_teammate_did_counts_too(world: World) -> None:
    run_id = await world.send("Tidy the folder")
    await world.stopped(run_id)
    await world.led_to(
        await world.led_to(run_id), ("local.codex.shell", "destructive"), ("demo.send_email", "external-send")
    )
    refused = await world.retry(run_id)
    assert refused.status_code == 409
    assert "A teammate it asked already" in refused.json()["detail"]
    assert "took a step on your computer" in refused.json()["detail"]
    assert "sent a pretend email" in refused.json()["detail"]


async def test_reading_is_no_reason_to_refuse(world: World) -> None:
    """A page opened after outside text is recorded as "external-send", but opening it again harms nobody."""
    run_id = await world.send("Look it up")
    await world.stopped(run_id)
    await world.led_to(run_id, ("browser.open", "external-send"), ("files.save", "write-internal"))
    assert (await world.retry(run_id)).status_code == 200


async def test_a_failed_run_whose_steps_are_gone_does_not_do_them_again(world: World) -> None:
    """On SQLite checkpoints live in memory: after a restart there's no step to go on from."""
    world.model.plan = [SEND]
    world.model.breaks_at = [1]
    run_id = await world.send("Send Sara the plan")
    assert (await world.run(run_id))["status"] == "failed"
    world.app.state.runs._graph = build_graph(InMemorySaver())

    refused = await world.retry(run_id)
    assert refused.status_code == 409
    assert refused.json()["detail"].startswith("It already sent a pretend email.")


async def test_only_the_person_it_works_for_can_try_it_again(world: World) -> None:
    world.model.breaks_at = [0]
    run_id = await world.send("What time is it?")
    async with world.app.state.sessionmaker() as db:  # as if someone else in this chat had asked
        await db.execute(update(Run).where(Run.id == uuid.UUID(run_id)).values(requester_id=None))
        await db.commit()
    refused = await world.retry(run_id)
    assert refused.status_code == 403
    assert "Only the person this was done for" in refused.json()["detail"]


async def test_the_teammates_it_asked_do_not_count_as_the_chat_moving_on(world: World) -> None:
    world.model.breaks_at = [0]
    run_id = await world.send("What time is it?")
    await world.led_to(await world.led_to(run_id))  # a task of a task, in this same chat

    assert (await world.retry(run_id)).status_code == 200
    await world.app.state.runs.wait_until_idle()
    assert await world.texts() == ["What time is it?", "Done."]


async def test_a_message_stopped_before_it_started_is_not_listed(world: World) -> None:
    run_id = await world.send("What time is it?")
    await world.stopped(run_id, started_at=None)
    assert await world.unanswered() == []


async def test_a_chat_that_moved_on_sends_the_message_again_instead(world: World) -> None:
    world.model.breaks_at = [0]
    run_id = await world.send("What time is it?")
    await world.send("Never mind, hello")

    refused = await world.retry(run_id)
    assert refused.status_code == 409
    assert refused.json()["code"] == "send_instead"
    assert [r["id"] for r in await world.unanswered()] == [run_id]  # still said, where it happened


async def test_a_chat_that_moved_on_after_it_sent_an_email_says_so_and_sends_nothing_again(world: World) -> None:
    """Sending the message again starts a run that doesn't know about the email."""
    world.model.plan = [SEND]
    world.model.breaks_at = [1]
    run_id = await world.send("Send Sara the plan")
    await world.send("Hello?")

    refused = await world.retry(run_id)
    assert refused.status_code == 409
    assert refused.json()["detail"] == "It already sent a pretend email. Say in the chat what's left to do."
    assert refused.json().get("code") != "send_instead"


async def test_another_bot_answering_the_same_message_does_not_get_in_the_way(world: World) -> None:
    kit = (await world.client.post(f"{world.org}/bots", json={"name": "Kit"})).json()
    group = await world.client.post(
        f"{world.org}/threads/groups", json={"title": "Both", "botIds": [world.bot, kit["id"]]}
    )
    world.thread = f"{world.org}/threads/{group.json()['id']}"
    world.model.breaks_at = [0]
    sent = await world.client.post(f"{world.thread}/messages", json={"text": "@sam and @kit, what time is it?"})
    await world.app.state.runs.wait_until_idle()
    first, _ = sent.json()["runIds"]
    assert (await world.run(first))["status"] == "failed"

    assert (await world.retry(first)).status_code == 200
    await world.app.state.runs.wait_until_idle()
    assert (await world.texts()).count("Done.") == 2


async def test_another_organization_cannot_try_a_run_again(world: World) -> None:
    world.model.breaks_at = [0]
    run_id = await world.send("What time is it?")
    world.client.cookies.clear()
    other = await sign_up(world.client, name="Bea", email="bea@other.dev")
    other_org = f"/api/v1/orgs/{other['organizations'][0]['id']}"
    assert (await world.client.post(f"{other_org}/runs/{run_id}/retry")).status_code == 404
