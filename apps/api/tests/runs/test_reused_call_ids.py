"""Some AI companies' tool-call ids aren't unique: "call_0" again in the next step, twice in one answer, or none at
all. Each call is still its own: it runs, and the model reads its own answer. (A run finds a call it met before by its
id, so a second "call_0" used to get the first one's answer without running.)"""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import pytest
from botdesk_plugin_sdk import PluginManifest, ToolContext, ToolSpec
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from pydantic import BaseModel
from sqlalchemy import select

from src.models import Run, ToolExecution
from src.runtime.call_ids import with_own_ids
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
    """Its AI company calls every tool call "call_0", step after step."""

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


async def test_an_id_used_again_in_a_later_step_is_a_new_call(desk: Any) -> None:
    app, client, model, notes, chat = desk
    model.plan = [("notes__write", {"text": "first"}), ("notes__write", {"text": "second"})]
    sent = await client.post(f"{chat}/messages", json={"text": "Write two notes"})
    assert sent.status_code == 201, sent.text
    await app.state.runs.wait_until_idle()

    assert notes.written == ["first", "second"]
    answers = [str(m.content) for m in model.prompts[-1] if isinstance(m, ToolMessage)]
    assert ["first" in answers[0], "second" in answers[1]] == [True, True], answers
    async with app.state.sessionmaker() as db:
        rows = (await db.scalars(select(ToolExecution).order_by(ToolExecution.created_at))).all()
        run = await db.scalar(select(Run).where(Run.id == uuid.UUID(sent.json()["runIds"][0])))
    assert [(row.args, row.status) for row in rows] == [
        ({"text": "first"}, "succeeded"),
        ({"text": "second"}, "succeeded"),
    ]
    assert run is not None and run.status == "succeeded"


def _call(call_id: str | None, text: str) -> dict[str, Any]:
    return {"name": "notes__write", "args": {"text": text}, "id": call_id, "type": "tool_call"}


def test_ids_nobody_used_stay_as_they_are() -> None:
    answer = AIMessage(content="", tool_calls=[_call("call_a", "1"), _call("call_b", "2")])
    assert with_own_ids(answer, [AIMessage(content="", tool_calls=[_call("call_c", "0")])]) is answer


def test_two_calls_with_one_id_in_one_answer_and_one_without() -> None:
    answer = AIMessage(content="", tool_calls=[_call("call_0", "1"), _call("call_0", "2"), _call(None, "3")])
    ids = [call["id"] for call in with_own_ids(answer, []).tool_calls]
    assert ids[0] == "call_0" and len(set(ids)) == 3 and all(ids)


def test_an_id_too_long_to_save_gets_a_short_one() -> None:
    fresh = with_own_ids(AIMessage(content="", tool_calls=[_call("x" * 200, "1")]), []).tool_calls[0]["id"]
    assert fresh is not None and len(fresh) <= 40  # what OpenAI accepts


def test_the_same_call_in_the_answer_s_own_blocks_gets_the_same_id() -> None:
    """Anthropic's and OpenAI's answers name the call a second time, in their content; both are sent back."""
    before = [AIMessage(content="", tool_calls=[_call("call_0", "0")])]
    blocks: list[str | dict[Any, Any]] = [
        {"type": "text", "text": "On it."},
        {"type": "tool_use", "id": "call_0", "name": "notes__write", "input": {"text": "1"}},
        {"type": "function_call", "id": "fc_1", "call_id": "call_0", "name": "notes__write", "arguments": "{}"},
    ]
    raw = [{"id": "call_0", "type": "function", "function": {"name": "notes__write", "arguments": "{}"}}]
    answer = with_own_ids(
        AIMessage(content=blocks, tool_calls=[_call("call_0", "1")], additional_kwargs={"tool_calls": raw}), before
    )
    fresh = answer.tool_calls[0]["id"]
    assert fresh != "call_0"
    assert answer.content == [
        blocks[0],
        {"type": "tool_use", "id": fresh, "name": "notes__write", "input": {"text": "1"}},
        {"type": "function_call", "id": "fc_1", "call_id": fresh, "name": "notes__write", "arguments": "{}"},
    ]
    assert answer.additional_kwargs["tool_calls"][0]["id"] == fresh
