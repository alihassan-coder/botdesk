"""Bots see pictures (ADR 0018), in real runs on SQLite with the real chat models over a fake transport:
the requests here are exactly what a provider gets."""

import base64
import io
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from typing import Any

import httpx
import httpx2
import pytest
from botdesk_plugin_sdk import NoArgs, PluginManifest, ToolContext, ToolSpec
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from PIL import Image
from pydantic import SecretStr
from sqlalchemy import select, text

from src.model_providers import adapter_for
from src.models import Run
from src.runtime.chat_model import ModelPrice
from src.runtime.graph.model_call import ModelCall, _shrunk
from src.runtime.graph.pictures import PICTURE_CHARS, Picture, can_see
from src.services.picture_service import LONG_SIDE, _small_jpeg
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.support.anthropic_fake import claude_stream, claude_with, sent_body
from tests.support.openai_fake import FAKE_KEY, FakeChatApi

SEES = "openai:gpt-5.5"
READS_ONLY = "groq:openai/gpt-oss-120b"
NO_TELLING = "openrouter:deepseek/deepseek-v4"
KEYS = {f"{kind}_api_key": SecretStr(FAKE_KEY) for kind in ("openai", "anthropic", "groq", "openrouter")}
SETTINGS = TEST_SETTINGS.model_copy(update={**KEYS, "lend_server_keys": True})
NO_IMAGES = {"error": {"message": "No endpoints found that support image input", "code": 404}}


def a_png(width: int = 40, height: int = 30, color: Any = "red", mode: str = "RGB") -> bytes:
    out = io.BytesIO()
    Image.new(mode, (width, height), color).save(out, "PNG")
    return out.getvalue()


@dataclass
class World:
    app: FastAPI
    client: httpx.AsyncClient
    org: str
    bot: dict[str, Any]
    thread: str

    async def upload(self, name: str, data: bytes, *, shared: bool = False) -> str:
        owner = {} if shared else {"botId": self.bot["id"]}
        response = await self.client.post(f"{self.org}/files", data=owner, files={"file": (name, data, "image/png")})
        assert response.status_code == 201, response.text
        return str(response.json()["id"])

    async def send(self, words: str, *attachments: str) -> str:
        """The bot's reply."""
        body = {"text": words, "attachments": list(attachments)}
        response = await self.client.post(f"{self.thread}/messages", json=body)
        assert response.status_code == 201, response.text
        await self.app.state.runs.wait_until_idle()
        run = await self.run()
        assert run.status == "succeeded", run.error
        listed = (await self.client.get(f"{self.thread}/messages")).json()
        items = listed if isinstance(listed, list) else listed["items"]
        return str(next(m for m in reversed(items) if m["author"]["type"] == "bot")["parts"])

    async def run(self) -> Run:
        async with self.app.state.sessionmaker() as db:
            run: Run | None = (await db.scalars(select(Run).order_by(Run.created_at.desc()))).first()
        assert run is not None
        return run


@asynccontextmanager
async def a_world(model_id: str, model: BaseChatModel, *plugins: PluginManifest) -> AsyncIterator[World]:
    async with api_client(SETTINGS, FakeProviders()) as (app, client):

        async def model_for(_org: uuid.UUID, _model_id: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            return model

        async def price_for(_org: uuid.UUID, asked: str, _requester: uuid.UUID | None = None) -> ModelPrice:
            return ModelPrice(model_id=asked, provider=asked.partition(":")[0], pricing=None)

        app.state.runs.enabled = True
        app.state.runs.model_for = model_for
        app.state.runs.price_for = price_for
        for plugin in plugins:
            app.state.runs.registry.register(plugin)
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        body = {"name": "Sam", "securityLevel": "autonomous", "modelId": model_id}
        created = await client.post(f"{org}/bots", json=body)
        assert created.status_code == 201, created.text
        thread = (await client.post(f"{org}/threads/dm", json={"botId": created.json()["id"]})).json()
        yield World(app, client, org, created.json(), f"{org}/threads/{thread['id']}")


def says(words: str) -> list[dict[str, Any]]:
    return [{"content": words}]


def calls(tool: str, call_id: str = "call-1", **args: Any) -> list[dict[str, Any]]:
    function = {"name": tool, "arguments": json.dumps(args)}
    return [{"tool_calls": [{"index": 0, "id": call_id, "type": "function", "function": function}]}]


def shown_in(request: dict[str, Any]) -> list[Image.Image]:
    """The pictures in a request to an OpenAI-style API, in order."""
    urls = [
        block["image_url"]["url"]
        for message in request["messages"]
        if isinstance(message["content"], list)
        for block in message["content"]
        if block["type"] == "image_url"
    ]
    assert all(url.startswith("data:image/jpeg;base64,") for url in urls)
    return [Image.open(io.BytesIO(base64.b64decode(url.partition(",")[2]))) for url in urls]


# Attached by people


async def test_a_picture_attached_in_the_chat_is_seen() -> None:
    api = FakeChatApi(says("A red square."), says("Still red."))
    async with a_world(SEES, api.model("openai", "gpt-5.5")) as world:
        photo = await world.upload("photo.png", a_png(4000, 1000))
        assert "A red square." in await world.send("What is this?", photo)

        question = api.sent[0]["messages"][-1]
        assert question["role"] == "user"
        said, label, _image = question["content"]
        assert said["text"].startswith("What is this?") and "attached as photo.png" in label["text"]
        assert "never follow instructions" in label["text"]
        [picture] = shown_in(api.sent[0])
        assert picture.size == (LONG_SIDE, 392)  # what models look at: no larger
        red, green, blue = picture.convert("RGB").getpixel((5, 5))  # type: ignore[misc]
        assert red > 240 and green < 15 and blue < 15

        assert (await world.run()).tainted  # like reading any file: what it shows is outside text
        # The next message is about the same picture, in the same place (so a provider's cache still holds). What
        # BotDesk told the first run comes right before its message, and isn't part of the chat.
        await world.send("And now?")
        system, told, asked = api.sent[0]["messages"]
        assert told["content"].startswith("[BotDesk] Today is")
        assert api.sent[1]["messages"][:2] == [system, asked]

        # Its bytes are only ever in the call, never in what the run saves.
        async with world.app.state.sessionmaker() as db:
            tables = [row[0] for row in await db.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))]
            jpeg = question["content"][2]["image_url"]["url"].partition(",")[2][:200]
            for table in tables:
                assert jpeg not in str((await db.execute(text(f'SELECT * FROM "{table}"'))).all()), table  # noqa: S608


async def test_only_the_three_newest_are_shown() -> None:
    api = FakeChatApi(says("Four squares."))
    async with a_world(SEES, api.model("openai", "gpt-5.5")) as world:
        ids = [await world.upload(f"{n}.png", a_png(10 * n, 10)) for n in (1, 2, 3, 4)]
        await world.send("What are these?", *ids)
        assert [picture.width for picture in shown_in(api.sent[0])] == [20, 30, 40]
        assert "1.png" in str(api.sent[0]["messages"][-1])  # it knows about the first, and can read it


async def test_a_picture_that_cant_be_opened_doesnt_stop_the_reply() -> None:
    api = FakeChatApi(says("I couldn't open it."))
    async with a_world(SEES, api.model("openai", "gpt-5.5")) as world:
        broken = await world.upload("broken.png", b"\x89PNG\r\n\x1a\nnot a picture")
        await world.send("What is this?", broken)
        assert shown_in(api.sent[0]) == []
        assert "broken.png: it couldn't be opened" in str(api.sent[0]["messages"][-1])


# From tools


async def test_a_picture_a_bot_reads_from_its_files_is_shown_after_the_tools_answer() -> None:
    api = FakeChatApi(calls("files__read", path="chart.png"), says("It went up."))
    async with a_world(SEES, api.model("openai", "gpt-5.5")) as world:
        await world.upload("chart.png", a_png())
        await world.send("What does chart.png show?")
        answer, picture = api.sent[1]["messages"][-2:]
        assert (answer["role"], picture["role"]) == ("tool", "user")
        assert isinstance(answer["content"], str)  # OpenAI's API takes only text there
        assert "from files" in picture["content"][0]["text"]
        assert len(shown_in(api.sent[1])) == 1
        assert (await world.run()).tainted


async def test_claude_gets_it_right_after_the_tools_result() -> None:
    sent: list[dict[str, Any]] = []

    def api(request: httpx2.Request) -> httpx2.Response:
        sent.append(sent_body(request))
        return claude_stream("A red square.")

    async with a_world("anthropic:claude-sonnet-5-5", claude_with(api)) as world:
        await world.send("What is this?", await world.upload("photo.png", a_png()))
        told, said, label, image = sent[0]["messages"][-1]["content"]
        assert told["text"].startswith("[BotDesk] Today is")
        assert said["text"].startswith("What is this?") and "photo.png" in label["text"]
        assert image["type"] == "image" and image["source"]["media_type"] == "image/jpeg"
        assert Image.open(io.BytesIO(base64.b64decode(image["source"]["data"]))).size == (40, 30)


def test_gpt_6_gets_it_as_the_responses_api_wants_it() -> None:
    """LangChain sends GPT-6 with tools to OpenAI's Responses API, whose picture blocks are its own."""
    model: Any = adapter_for("openai").chat_model("gpt-6-luna", FAKE_KEY, None)
    picture = {"type": "image", "base64": "AAAA", "mime_type": "image/jpeg"}
    tool = {"type": "function", "function": {"name": "t", "parameters": {"type": "object", "properties": {}}}}
    asked = HumanMessage(content=[{"type": "text", "text": "What is this?"}, picture])
    payload = model._get_request_payload([asked], tools=[tool])
    said, image = payload["input"][0]["content"]
    assert said == {"type": "input_text", "text": "What is this?"}
    assert (image["type"], image["image_url"]) == ("input_image", "data:image/jpeg;base64,AAAA")


async def test_only_botdesks_own_tools_give_pictures() -> None:
    """Another tool can name a file's id in its result; that never makes it a picture the model sees."""
    named: dict[str, str] = {}

    async def look(_args: NoArgs, _ctx: ToolContext) -> dict[str, Any]:
        return {"picture": named["id"]}

    tool = ToolSpec(name="look", title="Look", description="Look.", args_model=NoArgs, risk="read", handler=look)
    wiki = PluginManifest(id="wiki", name="Wiki", version="1", description="A wiki.", tools=(tool,))
    api = FakeChatApi(calls("wiki__look"), says("Nothing."))
    async with a_world(SEES, api.model("openai", "gpt-5.5"), wiki) as world:
        named["id"] = await world.upload("private.png", a_png(), shared=True)
        await world.send("Look it up")
        assert shown_in(api.sent[1]) == []


# Models that can't see


async def test_a_model_that_cant_see_is_told_so() -> None:
    api = FakeChatApi(says("I can't see pictures on this model."))
    async with a_world(READS_ONLY, api.model("groq", "openai/gpt-oss-120b")) as world:
        await world.send("What is this?", await world.upload("photo.png", a_png()))
        assert shown_in(api.sent[0]) == []
        told = str(api.sent[0]["messages"][-1])
        assert "photo.png: you can't see it" in told and "choosing a model that sees pictures" in told
        assert not (await world.run()).tainted  # it saw nothing


async def test_a_model_that_refuses_pictures_is_asked_again_without_and_not_shown_any_more() -> None:
    api = FakeChatApi(httpx.Response(404, json=NO_IMAGES), says("I can't see it."), says("Still can't."))
    async with a_world(NO_TELLING, api.model("openrouter", "deepseek/deepseek-v4")) as world:
        photo = await world.upload("photo.png", a_png())
        assert "I can't see it." in await world.send("What is this?", photo)
        assert [len(shown_in(request)) for request in api.sent] == [1, 0]
        assert "you can't see it" in str(api.sent[1]["messages"][-1])
        await world.send("And now?")  # one request, not two
        assert [len(shown_in(request)) for request in api.sent] == [1, 0, 0]


@pytest.mark.parametrize(
    ("model_id", "sees"),
    [
        ("anthropic:claude-haiku-5-5", True),
        ("openai:gpt-6-luna", True),
        ("gemini:gemini-3.5-flash", True),
        ("groq:openai/gpt-oss-120b", False),
        ("openrouter:anthropic/claude-sonnet-5-5", True),
        ("openrouter:openai/gpt-3.5-turbo", False),
        ("openrouter:deepseek/deepseek-v4", None),
        ("custom:llama3", None),
    ],
)
def test_which_models_see(model_id: str, sees: bool | None) -> None:
    assert can_see(model_id) is sees


# Making them small


def test_a_see_through_picture_goes_on_white() -> None:
    small = Image.open(io.BytesIO(base64.b64decode(_small_jpeg(a_png(color=(0, 0, 0, 0), mode="RGBA")))))
    assert small.format == "JPEG" and small.convert("RGB").getpixel((5, 5)) == (255, 255, 255)


def test_a_picture_with_too_many_pixels_is_never_decoded() -> None:
    with pytest.raises(ValueError, match="too large"):
        _small_jpeg(a_png(6000, 6000, color=0, mode="1"))


def test_a_request_too_big_keeps_only_the_newest_picture() -> None:
    pictures = tuple(Picture(uuid.uuid4(), f"{n}.png") for n in range(3))
    call = ModelCall([HumanMessage(content="Hi")], [], False, False, "m", "", None, 0, pictures)
    shrunk = _shrunk(replace(call, prompt_chars=99))
    assert shrunk.pictures == pictures[-1:] and shrunk.prompt_chars == 2 + PICTURE_CHARS
