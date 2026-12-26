"""Ali and Sara, their bot, and what they taught it: suggested as BotDesk does it after a run."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest

from src.models import Lesson
from src.services import lesson_service
from tests.away.conftest import Team, team

__all__ = ["School", "team"]

DISCOUNT = "Offer at most 10% discount."


@dataclass
class School:
    team: Team

    @property
    def org(self) -> str:
        return f"/api/v1/orgs/{self.team.org_id}"

    async def suggest(
        self,
        text: str = DISCOUNT,
        *,
        to: uuid.UUID | None = None,
        chat: uuid.UUID | None = None,
        replaces: str | None = None,
    ) -> str:
        """BotDesk asks this person (Ali unless said otherwise) on a card in their chat."""
        person = to or self.team.ali
        run_id = await self.team.run(by=person, chat=chat)
        async with self.team.db() as db:
            lesson = Lesson(
                org_id=self.team.org_id,
                bot_id=self.team.bot,
                run_id=run_id,
                thread_id=chat or (self.team.alis_chat if person == self.team.ali else self.team.saras_chat),
                signal="edited",
                about="Send an email",
                taught_by=person,
            )
            db.add(lesson)
            await db.flush()
            old = await db.get(Lesson, uuid.UUID(replaces)) if replaces else None
            await lesson_service.suggest(db, lesson, text=text, replaces=old)
            await db.commit()
            return str(lesson.id)

    async def answer(self, lesson: str, answer: str = "remember", **more: Any) -> httpx.Response:
        """As the web does it: with the lessons that make way, as whoever is signed in reads them now."""
        if answer == "remember" and "replaces" not in more:
            more["replaces"] = await self._making_way(lesson, more.get("forEveryone"))
        return await self.team.client.post(f"{self.org}/lessons/{lesson}/answer", json={"answer": answer, **more})

    async def _making_way(self, lesson: str, for_everyone: bool | None) -> list[dict[str, str]]:
        shown = [each for chat in await self._chats() for each in await self.cards(chat)]
        page = await self.page()
        found = next((each for each in [*shown, *page["gone"]] if each["id"] == lesson), None)
        if found is None:
            return []
        everyone = found["forEveryone"] if for_everyone is None else for_everyone
        return [
            {"id": each["id"], "text": each["text"]} for each in found["replaces"]["everyone" if everyone else "own"]
        ]

    async def _chats(self) -> list[uuid.UUID]:
        """The chats of whoever is signed in."""
        listed = await self.team.client.get(f"{self.org}/threads")
        return [uuid.UUID(chat["id"]) for chat in listed.json()] if listed.status_code == 200 else []

    async def taught(
        self, text: str = DISCOUNT, *, to: uuid.UUID | None = None, replaces: str | None = None, **more: Any
    ) -> str:
        """Suggested, and answered with yes by whoever is signed in."""
        lesson = await self.suggest(text, to=to, replaces=replaces)
        answered = await self.answer(lesson, **more)
        assert answered.status_code == 200, answered.text
        return lesson

    async def page(self) -> dict[str, Any]:
        shown = await self.team.client.get(f"{self.org}/bots/{self.team.bot}/lessons")
        assert shown.status_code == 200, shown.text
        found: dict[str, Any] = shown.json()
        return found

    async def kept(self) -> list[str]:
        return [lesson["text"] for lesson in (await self.page())["kept"]]

    async def cards(self, chat: uuid.UUID) -> list[dict[str, Any]]:
        shown = await self.team.client.get(f"{self.org}/lessons", params={"threadId": str(chat)})
        assert shown.status_code == 200, shown.text
        found: list[dict[str, Any]] = shown.json()
        return found

    async def group(self) -> uuid.UUID:
        """A chat Ali and Sara are both in, with the bot."""
        body = {"title": "Launch", "botIds": [str(self.team.bot)], "userIds": [str(self.team.sara)]}
        made = await self.team.client.post(f"{self.org}/threads/groups", json=body)
        assert made.status_code == 201, made.text
        return uuid.UUID(made.json()["id"])

    async def as_sara(self) -> None:
        await self.team.sign_in("sara@acme.dev")

    async def as_ali(self) -> None:
        await self.team.sign_in("ali@acme.dev")


@pytest.fixture
async def school(team: Team) -> AsyncIterator[School]:
    yield School(team)
