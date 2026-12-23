"""The demo plugin through the SDK's test helpers: no app, no database."""

from importlib.metadata import entry_points

import pytest
from botdesk_plugin_sdk import ENTRY_POINT_GROUP, validate_manifest
from botdesk_plugin_sdk.testing import FakeHttp, call_tool, make_context, undo_call
from pydantic import ValidationError

from botdesk_demo import DemoState, demo_plugin


def test_the_manifest_is_valid() -> None:
    manifest = validate_manifest(demo_plugin())
    assert manifest.id == "demo"
    assert len(manifest.tools) == 7


def test_it_is_registered_under_the_botdesk_entry_point() -> None:
    (entry,) = [ep for ep in entry_points(group=ENTRY_POINT_GROUP) if ep.name == "demo"]
    assert entry.load() is demo_plugin


async def test_notes_are_kept_per_organization() -> None:
    state = DemoState()
    plugin = demo_plugin(state)
    ctx = make_context()
    result = await call_tool(plugin, "create_note", {"title": "Q3 plan"}, ctx)
    assert result["notesInOrganization"] == 1
    await call_tool(plugin, "create_note", {"title": "Other org"})
    assert [n["title"] for n in state.notes[str(ctx.org_id)]] == ["Q3 plan"]


async def test_send_email_only_records_and_keeps_the_idempotency_key() -> None:
    state = DemoState()
    ctx = make_context(tool_call_id="c1")
    result = await call_tool(demo_plugin(state), "send_email", {"to": "sara@acme.dev", "subject": "Hi"}, ctx)
    assert result["sent"] is True
    assert state.sent[0]["key"] == "test:c1"
    with pytest.raises(ValidationError):
        await call_tool(demo_plugin(state), "send_email", {"to": "not an email", "subject": "Hi"})


async def test_a_draft_can_be_undone_twice_and_an_edited_one_stays() -> None:
    state = DemoState()
    plugin = demo_plugin(state)
    email = {"to": "sara@acme.dev", "subject": "Hi"}
    result = await call_tool(plugin, "draft_email", email)
    for _ in range(2):  # again after a crash in the middle
        assert (await undo_call(plugin, "draft_email", email, result)).undone is True
    assert (state.drafts, state.trash) == ([], [result["draft"]])

    edited = await call_tool(plugin, "draft_email", {**email, "subject": "Hello"})
    state.drafts = [{**edited["draft"], "body": "Written by a person"}]
    assert (await undo_call(plugin, "draft_email", email, edited)).undone is False
    assert state.drafts[0]["body"] == "Written by a person"


async def test_search_finds_topics_by_word() -> None:
    result = await call_tool(demo_plugin(), "search_kb", {"query": "refunds policy"})
    assert [hit["topic"] for hit in result["results"]] == ["refunds"]


async def test_call_api_goes_through_ctx_http_to_the_declared_host_only() -> None:
    plugin = demo_plugin()
    assert plugin.egress == ("postman-echo.com",)
    http = FakeHttp(plugin)  # refuses any host the manifest doesn't list
    http.route("GET", "https://postman-echo.com/get", json={"headers": {"x-api-key": "echoed"}})
    result = await call_tool(plugin, "call_api", {}, make_context(http=http))
    assert result == {"calledHost": "postman-echo.com", "status": 200, "account": None}
    assert http.requests[0].params == {"from": "botdesk-demo"}
    assert "echoed" not in str(result)  # the body (which could hold the key) never comes back
