"""A local agent's question reaches its owner's phone (ADR 0048), with nothing the agent wrote in it."""

import httpx

from tests.conftest import FakeProviders
from tests.local_agents.conftest import Desk
from tests.push.conftest import PUSH_HOST, Phone


async def test_the_owners_phone_says_that_it_asks_once(desk: Desk, providers: FakeProviders) -> None:
    phone = Phone("iPhone")

    def taken(request: httpx.Request) -> httpx.Response:
        phone.receive(request)
        return httpx.Response(201)

    providers.answer(PUSH_HOST, handler=taken)
    assert (await desk.client.put("/api/v1/push/device", json=phone.subscription())).status_code == 200
    thread = await desk.dm()
    await desk.send(thread, "Fix the failing test")
    turn = await desk.take_turn()
    ask = {
        "requestId": "req-1",
        "tool": "Bash",
        "kind": "execute",
        "title": "Run rm -rf secrets",
        "summary": "rm -rf secrets",
        "input": {"command": "rm -rf secrets"},
    }

    for _ in range(2):  # the app asks again until there's an answer
        assert (await desk.post(turn["id"], "permissions", ask)).json()["decision"] == "pending"
        await desk.app.state.runs.wait_until_idle()

    (shown,) = phone.shown
    assert (shown["title"], shown["body"]) == ("Coder needs your yes", "Do something on your computer")
