"""The away report on real Postgres: the same queries, with its own JSON, time zones and row locks."""

from datetime import timedelta
from typing import Any

import pytest

from src.core.database import utcnow
from tests.away.conftest import Team, make_team
from tests.conftest import Postgres

pytestmark = pytest.mark.postgres


async def test_a_night_of_work_is_reported_once_and_only_to_its_member(pg: Postgres) -> None:
    transport: Any = pg.client._transport
    team: Team = await make_team(transport.app, pg.client)
    sent = ("gmail.send", "external-send", "succeeded")
    await team.run("Send the invoices", tools=[sent, sent, ("browser.open", "read", "succeeded")])
    await team.run("Post the update", status="failed", error="The provider is down.")
    waiting = await team.run("Write to Sara", status="waiting_approval")
    await team.approval(waiting, team.alis_chat)
    await team.approval(waiting, team.alis_chat, "platform.create_bot")
    await team.run("Pay the invoice", status="needs_attention", error="It stopped while sending.")
    await team.run("Sara's own", by=team.sara, tools=[sent])

    first = await team.report()
    assert first["counts"] == {"done": 1, "answered": 0, "needsYou": 3, "failed": 1}
    assert [action["text"] for action in first["done"][0]["actions"]] == ["Sent 2 emails", "Read a web page"]

    await team.seen(first)
    assert (await team.report())["counts"] == first["counts"]  # a reload in the same visit
    await team.member(team.ali, last_seen_at=utcnow() - timedelta(minutes=5), previously_seen_at=None)
    assert (await team.report())["counts"] == {"done": 0, "answered": 0, "needsYou": 3, "failed": 0}
