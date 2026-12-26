"""What one process needs to talk to messaging apps: the way out, and the keys unsealed when they're used."""

import asyncio
from datetime import datetime

from src.channels.base import Channel, Reads
from src.channels.slack import socket
from src.channels.slack.client import SlackApi, SlackChannel, SlackKeys
from src.channels.slack.reading import SlackReads
from src.core.config import Settings
from src.core.secrets import CHANNELS_PURPOSE, build_secret_box
from src.models import ChannelApp


class ChannelHub:
    """main.py points `slack.transport` at the app's outbound network, and tests also swap `connect`: a pretend
    Slack answers both."""

    def __init__(self, settings: Settings) -> None:
        self._box = build_secret_box(settings, purpose=CHANNELS_PURPOSE)
        self.slack = SlackApi(settings.slack_api_url)
        self.connect: socket.Connect = socket.connect
        self.reads: Reads = SlackReads()
        # Set when an app came, went or got other keys: the listener looks again.
        self.changed = asyncio.Event()
        # Whether any organization uses Slack, as the listener of this process last saw it. False: nothing about Slack
        # asks the database anything. None: it hasn't looked.
        self.in_use: bool | None = None
        self.used = asyncio.Event()  # set for good once one does
        self.pace = 1.0  # seconds between two messages in one conversation: what Slack allows (tests: 0)
        self.pruned_at: datetime | None = None  # when this process last threw old rows away (`outbox.catch_up`)

    def looked(self, *, in_use: bool) -> None:
        self.in_use = in_use
        if in_use:
            self.used.set()

    def seal(self, keys: SlackKeys) -> str:
        return self._box.encrypt(keys.to_json())

    def keys_of(self, app: ChannelApp) -> SlackKeys:
        """`SecretUnreadable` after SECRET_KEY changed: the keys have to be pasted again."""
        return SlackKeys.from_json(self._box.decrypt(app.sealed_keys))

    def speak(self, app: ChannelApp) -> Channel:
        return SlackChannel(self.slack, self.keys_of(app), app_id=app.id, team_id=app.about["team_id"])

    async def close(self) -> None:
        await self.slack.close()
