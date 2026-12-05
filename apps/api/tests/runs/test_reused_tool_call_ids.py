"""Some providers reuse tool-call ids ("call_0") from one step to the next. A later call with a
reused id is its own call: it runs. The same call met again (a node replayed after a crash) still
finds its first record and never runs twice."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import pytest
from botdesk_plugin_sdk import PluginManifest, ToolContext, ToolSpec
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, ToolMessage
from pydantic import BaseModel
from sqlalchemy import select, update

from src.models import Run, ToolExecution
from src.runtime import tool_pipeline
from src.runtime.tool_pipeline import ToolCallRequest
from src.services.tool_execution_service import RunRef
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.support.models import PlannedModel


class NoteArgs(BaseModel):
    text: str


@dataclass
class Notes:
    written: list[str] = field(default_factory=list)


def _notes_plugin(notes: Notes) -> PluginManifest:
    async def write(args: NoteArgs, _ctx: ToolContext) -> dict[str, Any]:
        notes.written.append(args.text)
        return {"saved": args.text}

    tool = ToolSpec(
        name="write", title="Write a note", description="Writes a note.", args_model=NoteArgs,
        risk="write-internal", handler=write,
    )  # fmt: skip
    return PluginManifest(id="notes", name="Notes", version="1", description="Notes.", tools=(tool,))


class SameIdModel(PlannedModel):
    """A `PlannedModel` whose provider calls every tool call "call_0", step after step."""

    def _respond(self, messages: list[BaseMessage]) -> tuple[str, dict[str, Any] | None]:
        text, call = super()._respond(messages)
        return text, {**call, "id": "call_0"} if call else None


@pytest.fixture
async def desk() -> AsyncIterator[tuple[Any, Any, SameIdModel, Notes, str]]:
    async with api_client(TEST_SETTINGS, FakeProviders()) as (app, client):
        model = SameIdModel()

        async def model_for(_org: uuid.UUID, _model: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            return model

        notes = Notes()
        app.state.runs.registry.register(_notes_plugin(notes))
        app.state.runs.enabled = True
        app.state.runs.model_for = model_for
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Sam", "securityLevel": "autonomous"})).json()
        switch_on = {"plugins": [{"pluginId": "notes", "enabled": True, "connectionId": None}]}
        assert (await client.put(f"{org}/bots/{bot['id']}/tools", json=switch_on)).status_code == 200
        chat = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        yield app, client, model, notes, f"{org}/threads/{chat['id']}"


async def test_a_reused_id_in_a_later_step_is_a_new_call_that_runs(desk: Any) -> None:
    app, client, model, notes, chat = desk
    model.plan = [("notes__write", {"text": "first"}), ("notes__write", {"text": "second"})]
    sent = await client.post(f"{chat}/messages", json={"text": "Write two notes"})
    assert sent.status_code == 201, sent.text
    await app.state.runs.wait_until_idle()

    assert notes.written == ["first", "second"]
    answers = [str(m.content) for m in model.prompts[-1] if isinstance(m, ToolMessage)]
    assert answers == ['{"saved": "first"}', '{"saved": "second"}']
    async with app.state.sessionmaker() as db:
        rows = (await db.scalars(select(ToolExecution).order_by(ToolExecution.created_at))).all()
        run = await db.scalar(select(Run).where(Run.id == uuid.UUID(sent.json()["runIds"][0])))
    assert [(row.args, row.status) for row in rows] == [({"text": "first"}, "succeeded"), ({"text": "second"}, "succeeded")]
    assert run is not None and run.status == "succeeded"


async def test_the_same_call_met_again_in_its_step_finds_its_record(desk: Any) -> None:
    """A replayed node records its call again: same step, same id, same row. A later step with the
    same id and the same arguments is still a new call."""
    app, client, _model, _notes, chat = desk
    app.state.runs.enabled = False
    sent = (await client.post(f"{chat}/messages", json={"text": "Hi"})).json()
    run_id = uuid.UUID(sent["runIds"][0])
    async with app.state.sessionmaker() as db:
        run = await db.get(Run, run_id)
        assert run is not None
        ref = RunRef(run_id=run.id, org_id=run.org_id, thread_id=run.thread_id, bot_id=run.bot_id)
    registry = app.state.runs.registry
    call = tool_pipeline.prepare(
        registry, ToolCallRequest("call_0", "notes.write", {"text": "same"}), level="autonomous", tainted=False
    )

    async def record() -> Any:
        async with app.state.sessionmaker() as db:
            recorded = await tool_pipeline.record(db, ref, call, tainted=False, approval_expiry=timedelta(hours=1))
            await db.commit()
        return recorded

    async def next_step() -> None:
        async with app.state.sessionmaker() as db:
            await db.execute(update(Run).where(Run.id == run_id).values(steps_used=Run.steps_used + 1))
            await db.commit()

    await next_step()
    first = await record()
    replayed = await record()
    await next_step()
    later = await record()

    assert first.created and not replayed.created
    assert replayed.execution.id == first.execution.id
    assert later.created and later.execution.id != first.execution.id
