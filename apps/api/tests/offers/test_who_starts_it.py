"""An offer only when a routine could start (ADR 0065). A plan of the person's own that nobody chose answers what they
write themselves and nothing else (ADR 0046): a routine would fail each morning."""

import uuid
from typing import Any

import pytest
from sqlalchemy import update

from src.models import Organization
from tests.local_agents.conftest import Desk, desk
from tests.offers.conftest import EMAILS, asked_before

__all__ = ["desk"]


@pytest.fixture(autouse=True)
def no_key_anywhere(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    """As on a real server: the stand-in model of the other tests isn't there either."""
    settings = desk.real_models.settings.model_copy(update={"stand_in_model": False})
    monkeypatch.setattr(desk.real_models, "settings", settings)


async def asks_through_its_computer(desk: Desk) -> list[dict[str, Any]]:
    """The third morning, answered by Claude Code on Ali's computer. The offers in the chat after it."""
    chat = await desk.dm()
    await asked_before(desk.app, desk.org, chat, desk.bot_id, by="ali@acme.dev")
    run_id = await desk.send(chat, EMAILS)
    turn = await desk.take_turn()
    assert (await desk.finish(turn["id"], reply="Three new emails.")).is_success
    assert (await desk.run(run_id)).status == "succeeded"
    shown = await desk.client.get(f"{desk.org}/offers", params={"threadId": chat.rsplit("/", 1)[1]})
    assert shown.status_code == 200, shown.text
    found: list[dict[str, Any]] = shown.json()
    return found


async def organization_uses(desk: Desk, model_id: str) -> None:
    async with desk.db() as db:
        org_id = uuid.UUID(desk.org.rsplit("/", 1)[1])
        await db.execute(update(Organization).where(Organization.id == org_id).values(default_model_id=model_id))
        await db.commit()


async def test_not_when_only_their_own_plan_answers_it(desk: Desk) -> None:
    await desk.bot(model_id="")
    assert await asks_through_its_computer(desk) == []


async def test_when_somebody_chose_their_ai_tool_for_the_bot(desk: Desk) -> None:
    (card,) = await asks_through_its_computer(desk)
    assert (card["words"], card["status"]) == (EMAILS, "open")
    assert card["computerAgent"] == "claude-code"


async def test_when_the_organization_chose_it(desk: Desk) -> None:
    await desk.bot(model_id="")
    await organization_uses(desk, "desktop:claude-code/default")
    (card,) = await asks_through_its_computer(desk)
    assert card["computerAgent"] == "claude-code"


async def test_a_backup_starts_it_too(desk: Desk) -> None:
    await desk.bot(model_id="", backup_model_id="openai:gpt-backup")
    (card,) = await asks_through_its_computer(desk)
    assert card["computerAgent"] is None
