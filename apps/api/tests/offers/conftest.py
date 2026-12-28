"""Ali and Sara, their bot Scout, and what they asked it for on which mornings (in Karachi). BotDesk looks at the last
of these runs as it does when a run ends, at a time the test names."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, true, update

from src.core.database import utcnow
from src.models import Bot, Message, Run, User
from src.services import offer_service, offer_signals
from tests.away.conftest import Team, team

__all__ = ["Asking", "team"]

EMAILS = "Summarise yesterday's new emails"
KARACHI = "Asia/Karachi"
# 21 December 2026 is a Monday.
MON, TUE, WED, THU, FRI = (f"2026-12-{day} 09:05" for day in range(21, 26))
A_MINUTE = timedelta(minutes=1)


def at(moment: str, zone: str = KARACHI) -> datetime:
    return datetime.fromisoformat(moment).replace(tzinfo=ZoneInfo(zone))


@dataclass
class Asking:
    team: Team

    @property
    def org(self) -> str:
        return f"/api/v1/orgs/{self.team.org_id}"

    async def lives_in(self, zone: str | None, *who: uuid.UUID) -> None:
        async with self.team.db() as db:
            await db.execute(update(User).where(User.id.in_(who)).values(timezone=zone))
            await db.commit()

    async def asks(
        self,
        moment: str,
        text: str = EMAILS,
        *,
        by: uuid.UUID | None = None,
        chat: uuid.UUID | None = None,
        parts: list[dict[str, Any]] | None = None,
        **run: Any,
    ) -> uuid.UUID:
        """One message (Ali's, in his own chat), the run that answered it, and its answer."""
        person = by or self.team.ali
        thread = chat or (self.team.alis_chat if person == self.team.ali else self.team.saras_chat)
        when = at(moment)
        message = self.message(when, thread, "user", person, parts or [{"type": "text", "text": text}])
        answered: dict[str, Any] = {"status": "succeeded", "bot_id": self.team.bot, "created_at": when, **run}
        row = Run(
            id=uuid.uuid4(),
            org_id=self.team.org_id,
            thread_id=thread,
            trigger_message_id=message.id,
            requester_id=person,
            max_steps=10,
            max_seconds=60,
            finished_at=when + A_MINUTE,
            **answered,
        )
        await self.team.add(message, row)
        if row.status == "succeeded":
            await self.answers(row.id, when + A_MINUTE)
        return row.id

    async def answers(self, run_id: uuid.UUID, when: datetime) -> None:
        async with self.team.db() as db:
            run = await db.get_one(Run, run_id)
            reply = self.message(when, run.thread_id, "bot", run.bot_id, [{"type": "text", "text": "Done."}])
            db.add(reply)
            await db.flush()
            run.reply_message_id = reply.id
            await db.commit()

    async def works_by_itself(self, moment: str, kind: str = "routine-run", *, answered: str | None = None) -> None:
        """A routine, a follow-up or an event starts it in Ali's chat, and it writes there."""
        when, thread = at(moment), self.team.alis_chat
        trigger = self.message(when, thread, "system", None, [{"type": kind, "name": "Newsletter"}])
        run = Run(
            id=uuid.uuid4(),
            org_id=self.team.org_id,
            bot_id=self.team.bot,
            thread_id=thread,
            trigger_message_id=trigger.id,
            requester_id=self.team.ali,
            status="succeeded",
            max_steps=10,
            max_seconds=60,
            created_at=when,
        )
        await self.team.add(trigger, run)
        await self.answers(run.id, at(answered) if answered else when + A_MINUTE)

    async def teammate(self, name: str = "Sales", **values: Any) -> uuid.UUID:
        """Another bot in the organization, which asks before it acts unless said otherwise."""
        bot = Bot(id=uuid.uuid4(), org_id=self.team.org_id, name=name, handle=name.lower(), **values)
        await self.team.add(bot)
        return bot.id

    async def hands_on(self, run_id: uuid.UUID, to: uuid.UUID) -> uuid.UUID:
        """The bot of this run gave a teammate a part of the work, and it did it."""
        async with self.team.db() as db:
            above = await db.get_one(Run, run_id)
            when, thread, asker, hop = above.created_at + A_MINUTE / 4, above.thread_id, above.bot_id, above.hop + 1
        card = self.message(when, thread, "bot", asker, [{"type": "handoff"}])
        run = Run(
            id=uuid.uuid4(),
            org_id=self.team.org_id,
            bot_id=to,
            thread_id=thread,
            trigger_message_id=card.id,
            parent_run_id=run_id,
            requester_id=self.team.ali,
            hop=hop,
            status="succeeded",
            max_steps=10,
            max_seconds=60,
            created_at=when,
        )
        await self.team.add(card, run)
        await self.answers(run.id, when + A_MINUTE / 4)
        return run.id

    async def asked(self, *moments: str, text: str = EMAILS, **more: Any) -> uuid.UUID:
        """The same thing at each of these times. Returns the last run."""
        runs = [await self.asks(moment, text, **more) for moment in moments]
        return runs[-1]

    def message(
        self, when: datetime, thread: uuid.UUID, author: str, by: uuid.UUID | None, parts: list[dict[str, Any]]
    ) -> Message:
        return Message(
            id=uuid.uuid4(),
            org_id=self.team.org_id,
            thread_id=thread,
            author_type=author,
            author_id=by,
            parts=parts,
            created_at=when,
        )

    async def says(self, moment: str, text: str = "Sure.", *, author: str = "bot") -> None:
        by = {"bot": self.team.bot, "user": self.team.ali, "system": None}[author]
        parts = [{"type": "text", "text": text}]
        await self.team.add(self.message(at(moment), self.team.alis_chat, author, by, parts))

    async def ends(self, run_id: uuid.UUID, moment: str, *, person: uuid.UUID | None = None) -> str | None:
        """What BotDesk does when this run has ended. The offer it made, if it made one."""
        async with self.team.db() as db:
            run = await db.get(Run, run_id)
            assert run is not None and run.requester_id is not None
            now = at(moment) + 2 * A_MINUTE
            habit = await offer_signals.habit(
                db, run_id, thread_id=run.thread_id, person_id=person or run.requester_id, now=now
            )
            made = await offer_service.offer(db, habit, now=now) if habit else None
            if made is None:
                return None
            made.created_at = now
            await db.commit()
            return str(made.id)

    async def offered(self, *moments: str, text: str = EMAILS, **more: Any) -> str | None:
        return await self.ends(await self.asked(*moments, text=text, **more), moments[-1])

    async def an_offer(self, text: str = EMAILS) -> str:
        offer = await self.offered(WED, THU, FRI, text=text)
        assert offer is not None
        return offer

    async def cards(self, chat: uuid.UUID | None = None) -> list[dict[str, Any]]:
        params = {"threadId": str(chat or self.team.alis_chat)}
        shown = await self.team.client.get(f"{self.org}/offers", params=params)
        assert shown.status_code == 200, shown.text
        found: list[dict[str, Any]] = shown.json()
        return found

    async def answer(self, offer: str, answer: str = "yes", **more: Any) -> httpx.Response:
        return await self.team.client.post(f"{self.org}/offers/{offer}/answer", json={"answer": answer, **more})

    async def routines(self) -> list[dict[str, Any]]:
        listed = await self.team.client.get(f"{self.org}/routines")
        assert listed.status_code == 200, listed.text
        found: list[dict[str, Any]] = listed.json()
        return found

    async def makes_a_routine(self, **changed: Any) -> dict[str, Any]:
        routine = {"botId": str(self.team.bot), "name": "Emails", "instructions": EMAILS, "cron": "0 8 * * *"}
        made = await self.team.client.post(f"{self.org}/routines", json={**routine, "timezone": KARACHI, **changed})
        assert made.status_code == 201, made.text
        found: dict[str, Any] = made.json()
        return found

    async def said(self) -> list[dict[str, Any]]:
        """The chat's messages, the oldest first."""
        found = await self.team.client.get(f"/api/v1/orgs/{self.team.org_id}/threads/{self.team.alis_chat}/messages")
        assert found.status_code == 200, found.text
        messages: list[dict[str, Any]] = found.json()
        return messages


async def asked_before(app: FastAPI, org: str, chat: str, bot_id: str, *, by: str | None = None) -> None:
    """For a real run on SQLite: the same at this time on the two days before (in Karachi, where the clocks never
    change). `org`, `chat`: their addresses. `by`: the email of who asked; left out, the only person there is."""
    org_id, thread = (uuid.UUID(address.rsplit("/", 1)[1]) for address in (org, chat))
    async with app.state.sessionmaker() as db:
        person = (await db.scalars(select(User).where(User.email == by if by else true()))).one()
        person.timezone = KARACHI
        for back in (2, 1):
            when = utcnow() - timedelta(days=back)
            text = [{"type": "text", "text": EMAILS}]
            message = Message(
                id=uuid.uuid4(), org_id=org_id, thread_id=thread, author_type="user", author_id=person.id, parts=text,
                created_at=when,
            )  # fmt: skip
            db.add(message)
            await db.flush()
            run = Run(
                org_id=org_id, bot_id=uuid.UUID(bot_id), thread_id=thread, trigger_message_id=message.id,
                requester_id=person.id, status="succeeded", max_steps=10, max_seconds=60, created_at=when,
            )  # fmt: skip
            db.add(run)
        await db.commit()


@pytest.fixture
async def asking(team: Team) -> AsyncIterator[Asking]:
    found = Asking(team)
    await found.lives_in(KARACHI, team.ali, team.sara)
    yield found
