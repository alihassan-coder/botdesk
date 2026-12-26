"""Opens what the queue brings to a server that slept, and puts it through the same door as everything else (ADR 0063).
Nothing calls it yet: it waits for the queue of the sleeping server (ADR 0061)."""

import logging
from datetime import timedelta

from sqlalchemy import select, update

from src.channels.base import Door
from src.channels.slack.mailbox import Letter, is_signed, opened, whose
from src.core.database import as_utc, utcnow
from src.core.secrets import SecretUnreadable, plain_secrets
from src.models import ChannelApp
from src.runtime.runner import RunManager
from src.services import channel_service

logger = logging.getLogger(__name__)

NOTED_EVERY = timedelta(minutes=1)


class Mailbox:
    def __init__(self, runs: RunManager, door: Door) -> None:
        self._runs, self._door = runs, door
        self._secrets = plain_secrets(runs.settings)

    async def receive(self, letter: Letter) -> bool:
        """True: it's through the door. False: it's nobody's, and bringing it again won't help. Raises when it couldn't
        be saved: then the queue has to bring it again."""
        org_id = whose(self._secrets, letter.address)
        if org_id is None:
            return False
        async with self._runs.sessionmaker() as db:
            app = await db.scalar(
                select(ChannelApp).where(ChannelApp.org_id == org_id, ChannelApp.kind == channel_service.SLACK)
            )
        if app is None or app.state != "on":
            return False
        try:
            signing = self._runs.channels.keys_of(app).signing
        except SecretUnreadable:
            return False
        if not signing or not is_signed(letter, signing):
            logger.warning("A call in Slack's name had no valid signature. It was left out.")
            return False
        envelope = opened(letter, app.id)
        if envelope is None:
            return False
        await self._door.receive(envelope)
        if app.last_heard_at is None or utcnow() - as_utc(app.last_heard_at) > NOTED_EVERY:
            async with self._runs.sessionmaker() as db:
                await db.execute(update(ChannelApp).where(ChannelApp.id == app.id).values(last_heard_at=utcnow()))
                await db.commit()
        return True
