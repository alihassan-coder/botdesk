"""The whole way (ADR 0048): a bot works, stops for a yes, and the phone of the person it works for says so."""

import uuid

import httpx
from langchain_core.language_models import BaseChatModel
from sqlalchemy import select

from src.models import PushNotice
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.push.conftest import PUSH_HOST, Phone
from tests.support.models import PlannedModel

SEND = ("demo__send_email", {"to": "sara@example.com", "subject": "Numbers", "body": "The secret is 4711"})


async def test_a_run_that_waits_for_a_yes_reaches_the_phone_and_a_quick_answer_does_not(
    providers: FakeProviders,
) -> None:
    phone, model = Phone("iPhone"), PlannedModel(plan=[SEND])

    async def model_for(_org: uuid.UUID, _model: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
        return model

    def taken(request: httpx.Request) -> httpx.Response:
        phone.receive(request)
        return httpx.Response(201)

    providers.answer(PUSH_HOST, handler=taken)
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        app.state.runs.enabled = True
        app.state.runs.model_for = model_for
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Scout", "securityLevel": "ask-before-acting"})).json()
        chat = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        assert (await client.put("/api/v1/push/device", json=phone.subscription())).status_code == 200

        await client.post(f"{org}/threads/{chat['id']}/messages", json={"text": "Send Sara the numbers"})
        await app.state.runs.wait_until_idle()

        (approval,) = (await client.get(f"{org}/approvals?status=pending")).json()
        (shown,) = phone.shown
        assert shown["title"] == "Scout needs your yes"
        assert shown["path"].startswith(f"/approvals/{approval['id']}?org=")
        assert "4711" not in str(shown) and "sara" not in str(shown)

        decided = await client.post(f"{org}/approvals/{approval['id']}/decide", json={"decision": "approve"})
        assert decided.status_code == 200, decided.text
        await app.state.runs.wait_until_idle()

        assert len(phone.shown) == 1  # done within seconds: the answer is in the chat
        async with app.state.runs.sessionmaker() as db:
            assert list(await db.scalars(select(PushNotice.kind))) == ["approval"]
