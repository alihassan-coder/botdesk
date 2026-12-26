"""Slack's calls, as BotDesk needs them. Every failure is one of the five in `channels.base`: what the outbox does
next hangs on which one. No error here holds a key, an address with a secret in it, or people's words."""

import json
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from src.channels.base import (
    Address,
    Card,
    Document,
    Envelope,
    Gone,
    MaybeSent,
    NotSent,
    Refused,
    Text,
    TheirFile,
    Upload,
    Wait,
)
from src.channels.slack import writing

API_URL = "https://slack.com/api"
FILES_HOST = "files.slack.com"
TIMEOUT = httpx.Timeout(15.0, connect=5.0)
FILE_TIMEOUT = httpx.Timeout(60.0, connect=5.0)
PAGE = 200
MOST_PAGES = 5  # of one conversation, in one look back
NO_HINT_WAIT = 30.0  # asked to wait without saying how long

# "Some aspect of the operation may have succeeded": for these nobody knows.
_UNSURE = frozenset({"fatal_error", "internal_error", "service_unavailable", "request_timeout"})
_SLOW_DOWN = frozenset({"ratelimited", "rate_limited", "message_limit_exceeded"})
_LATER = frozenset({"org_login_required", "team_added_to_org"})  # the workspace is being moved
_GONE = frozenset({"account_inactive", "invalid_auth", "not_authed", "token_expired", "token_revoked"})
_NOT_THERE = frozenset({"message_not_found", "thread_not_found"})


@dataclass(frozen=True)
class SlackKeys:
    """`bot` answers and reads the app's own conversations. `app` only opens a line. `signing` proves that a call
    to our mailbox came from Slack; it's needed only on a server that sleeps."""

    bot: str = field(repr=False)
    app: str = field(default="", repr=False)
    signing: str = field(default="", repr=False)

    def to_json(self) -> str:
        return json.dumps({"bot": self.bot, "app": self.app, "signing": self.signing})

    @classmethod
    def from_json(cls, saved: str) -> "SlackKeys":
        found = json.loads(saved)
        return cls(bot=found["bot"], app=found.get("app", ""), signing=found.get("signing", ""))


@dataclass(frozen=True)
class Whoami:
    team_id: str
    team: str
    url: str
    bot_id: str
    bot_user_id: str
    permissions: frozenset[str] | None  # None: Slack didn't say


class SlackApi:
    """Slack's Web API over one connection pool. `transport` replaces the network (tests' fake Slack); set it before
    the first call."""

    def __init__(self, api_url: str = API_URL, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.api_url = api_url.rstrip("/")
        self.transport = transport
        self._http: httpx.AsyncClient | None = None

    @property
    def http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=TIMEOUT, transport=self.transport, follow_redirects=False)
        return self._http

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    async def call(self, method: str, key: str, **args: Any) -> dict[str, Any]:
        found, _ = await self._ask(method, key, args)
        return found

    async def whoami(self, key: str) -> Whoami:
        found, headers = await self._ask("auth.test", key, {})
        scopes = headers.get("x-oauth-scopes")
        return Whoami(
            team_id=str(found.get("team_id", "")),
            team=str(found.get("team", "")),
            url=str(found.get("url", "")),
            bot_id=str(found.get("bot_id", "")),
            bot_user_id=str(found.get("user_id", "")),
            permissions=frozenset(each.strip() for each in scopes.split(",")) if scopes is not None else None,
        )

    async def open_line(self, app_key: str) -> str:
        """The address of a new line. It holds a ticket: it's a secret, and works once."""
        return str((await self.call("apps.connections.open", app_key))["url"])

    async def _ask(self, method: str, key: str, args: Mapping[str, Any]) -> tuple[dict[str, Any], httpx.Headers]:
        form = {
            name: value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            for name, value in args.items()
            if value is not None
        }
        try:
            response = await self.http.post(
                f"{self.api_url}/{method}", data=form, headers={"Authorization": f"Bearer {key}"}
            )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            raise NotSent(f"{method}: no connection to Slack.") from None
        except httpx.TransportError:
            raise MaybeSent(f"{method}: the connection to Slack broke.") from None
        if response.status_code == 429:
            raise Wait(_seconds(response.headers.get("retry-after")))
        if response.status_code >= 500:
            raise MaybeSent(f"{method}: Slack answered {response.status_code}.")
        if response.status_code >= 300:
            raise Refused(f"http_{response.status_code}")
        try:
            found = response.json()
        except ValueError:
            raise MaybeSent(f"{method}: Slack's answer couldn't be read.") from None
        if not isinstance(found, dict):
            raise MaybeSent(f"{method}: Slack's answer couldn't be read.")
        if found.get("ok") is True:
            return found, response.headers
        raise _failure(method, str(found.get("error", "unknown"))[:80])


def _failure(method: str, code: str) -> Exception:
    if code in _GONE:
        return Gone(f"{method}: {code}")
    if code in _SLOW_DOWN:
        return Wait(NO_HINT_WAIT)
    if code in _UNSURE:
        return MaybeSent(f"{method}: {code}")
    if code in _LATER:
        return NotSent(f"{method}: {code}")
    return Refused(code)


def _seconds(retry_after: str | None) -> float:
    try:
        return max(1.0, float(retry_after or NO_HINT_WAIT))
    except ValueError:
        return NO_HINT_WAIT


class SlackChannel:
    """One organization's Slack app (`channels.base.Channel`)."""

    longest_text = writing.LONGEST_MARKDOWN

    def __init__(self, api: SlackApi, keys: SlackKeys, *, app_id: uuid.UUID, team_id: str) -> None:
        self._api = api
        self._keys = keys
        self._app_id = app_id
        self._team_id = team_id

    async def send(self, to: Address, what: Text | Card, mark: str) -> str:
        sent = await self._api.call(
            "chat.postMessage",
            self._keys.bot,
            channel=to.chat_id,
            thread_ts=to.thread_id,
            reply_broadcast=True if isinstance(what, Text) and what.everywhere and to.thread_id else None,
            # Never previews: Slack would fetch a link nobody clicked, and a tricked bot could send data out in it.
            unfurl_links=False,
            unfurl_media=False,
            metadata={"event_type": writing.MARK_NAME, "event_payload": {"mark": mark}},
            **writing.message(what),
        )
        return str(sent["ts"])

    async def find(self, to: Address, mark: str, since: datetime) -> str | None:
        for message in await self._read(to.chat_id, to.thread_id, oldest=f"{since.timestamp():.6f}"):
            metadata = message.get("metadata") or {}
            shows = [file.get("id") for file in message.get("files") or []]
            if (metadata.get("event_payload") or {}).get("mark") == mark or mark in shows:
                return str(message["ts"])
        return None

    async def edit(self, to: Address, message_id: str, what: Text | Card) -> None:
        said = writing.message(what)
        said.pop("username", None)  # chat.update knows no such argument
        await self._api.call("chat.update", self._keys.bot, channel=to.chat_id, ts=message_id, **said)

    async def take_away(self, to: Address, message_id: str) -> None:
        try:
            await self._api.call("chat.delete", self._keys.bot, channel=to.chat_id, ts=message_id)
        except Refused as refused:
            if refused.code not in _NOT_THERE:
                raise

    async def hand_over(self, what: Document) -> Upload:
        ticket = await self._api.call(
            "files.getUploadURLExternal", self._keys.bot, filename=what.name, length=len(what.data)
        )
        address = str(ticket["upload_url"])
        if not _is_slacks_file_host(address):
            raise Refused("upload_address")
        try:
            done = await self._api.http.post(
                address,
                content=what.data,
                headers={"Content-Type": "application/octet-stream"},
                timeout=FILE_TIMEOUT,
            )
        except httpx.TransportError:  # nobody has seen it: handing it over again is harmless
            raise NotSent("A file couldn't be handed to Slack.") from None
        if done.status_code == 429:
            raise Wait(_seconds(done.headers.get("retry-after")))
        if done.status_code != 200:
            raise NotSent(f"Slack answered {done.status_code} to a file.")
        return Upload(file_id=str(ticket["file_id"]))

    async def finish(self, to: Address, upload: Upload, what: Document, *, again: bool = False) -> None:
        """`again`: an earlier try may have worked. Slack finishes a file only once, so then a no means it's there."""
        try:
            await self._api.call(
                "files.completeUploadExternal",
                self._keys.bot,
                files=[{"id": upload.file_id, "title": what.name}],
                channel_id=to.chat_id,
                thread_ts=to.thread_id,
                username=writing.shown_name(what.by) if what.by else None,
            )
        except Refused:
            if not again:
                raise

    async def fetch(self, file: TheirFile, most: int) -> bytes:
        """The key goes to `https://files.slack.com` and nowhere else, whatever address came with the file: other
        apps can put any address there. A redirect isn't followed."""
        if not _is_slacks_file_host(file.url):
            raise Refused("kept_elsewhere")
        try:
            async with self._api.http.stream(
                "GET", file.url, headers={"Authorization": f"Bearer {self._keys.bot}"}, timeout=FILE_TIMEOUT
            ) as response:
                if response.status_code == 429:
                    raise Wait(_seconds(response.headers.get("retry-after")))
                if response.status_code >= 500:
                    raise NotSent(f"Slack answered {response.status_code} for a file.")
                if response.status_code != 200 or _is_a_sign_in_page(response, file):
                    raise Refused("not_given")
                got = bytearray()
                async for piece in response.aiter_bytes():
                    got += piece
                    if len(got) > most:
                        raise Refused("too_big")
                return bytes(got)
        except httpx.TransportError:
            raise NotSent("A file couldn't be fetched from Slack.") from None

    async def missed(self, chat_id: str, threads: Sequence[str], since: datetime) -> list[Envelope]:
        oldest = f"{since.timestamp():.6f}"
        found: dict[str, dict[str, Any]] = {}
        for thread in (None, *threads):
            for message in await self._read(chat_id, thread, oldest=oldest):
                if float(message["ts"]) > since.timestamp():  # a thread always brings its first message along
                    found[str(message["ts"])] = message
        return [self._as_event(chat_id, found[ts]) for ts in sorted(found, key=float)]

    async def read_again(self, to: Address, message_id: str) -> Envelope | None:
        for message in await self._read(to.chat_id, to.thread_id, oldest=message_id, latest=message_id):
            if str(message.get("ts")) == message_id:
                return self._as_event(to.chat_id, message)
        return None

    async def _read(
        self, chat_id: str, thread_id: str | None, *, oldest: str, latest: str | None = None
    ) -> list[dict[str, Any]]:
        method = "conversations.replies" if thread_id else "conversations.history"
        messages: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(MOST_PAGES):
            try:
                page = await self._api.call(
                    method,
                    self._keys.bot,
                    channel=chat_id,
                    ts=thread_id,
                    oldest=oldest,
                    latest=latest,
                    inclusive=True,
                    include_all_metadata=True,
                    limit=PAGE,
                    cursor=cursor,
                )
            except Refused as refused:
                if refused.code in _NOT_THERE:
                    return messages
                raise
            messages += [each for each in page.get("messages", []) if "ts" in each]
            cursor = (page.get("response_metadata") or {}).get("next_cursor") or None
            if cursor is None:
                break
        return messages

    def _as_event(self, chat_id: str, message: dict[str, Any]) -> Envelope:
        """What was read back looks like what would have been delivered, so one reader is enough."""
        event = {**message, "type": "message", "channel": chat_id, "channel_type": "im"}
        return Envelope(self._app_id, "events_api", {"team_id": self._team_id, "event": event})


def _is_slacks_file_host(address: str) -> bool:
    try:
        parts = urlsplit(address)
        return (
            parts.scheme == "https"
            and parts.hostname == FILES_HOST
            and parts.port in (None, 443)
            and parts.username is None
            and parts.password is None
        )
    except ValueError:
        return False


def _is_a_sign_in_page(response: httpx.Response, file: TheirFile) -> bool:
    """Without the permission for files Slack answers 200 with a page to sign in, not the file."""
    kind = response.headers.get("content-type", "")
    return kind.startswith("text/html") and not (file.content_type or "").startswith("text/html")
