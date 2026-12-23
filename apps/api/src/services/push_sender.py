"""Sends one notification to one device's push service (Google's, Apple's, Mozilla's…; ADR 0048).

The address came from a browser, so it's treated like one a stranger typed in: https only
(`web_push.check_endpoint`), public addresses only through `GuardedTransport` (also for self-hosters who let
model servers be private), no redirects, and the answer's body is never read: only its status and
`Retry-After`."""

import asyncio
import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

import httpx

from src.core import web_push
from src.core.config import Settings
from src.core.url_guard import GuardedTransport, HostNotFound, Resolver, UnsafeUrl, resolve_host
from src.core.web_push import BadSubscription
from src.models import PushSubscription
from src.services.push_service import push_box

log = logging.getLogger(__name__)

TIMEOUT = httpx.Timeout(5.0, connect=3.0)
AT_MOST_SECONDS = 8.0  # all of it: an answer that trickles in counts too
LONGEST_WAIT = timedelta(hours=1)
# Who a push service can turn to about a server that has no public address of its own.
PROJECT_URL = "https://github.com/alihassan-coder/botdesk"


@dataclass(frozen=True)
class PushMessage:
    """What the service worker shows (`apps/web/public/sw.js` reads this shape)."""

    title: str
    body: str
    path: str  # a page of the web app, "/approvals/…"
    tag: str  # the same tag replaces, on the phone and while it waits at the push service
    urgent: bool = False  # wakes a phone that is saving its battery
    lasts: timedelta = timedelta(hours=12)  # how long the push service keeps it for a phone that's off

    def payload(self) -> bytes:
        said = {"v": 1, "title": self.title, "body": self.body, "path": self.path, "tag": self.tag}
        return json.dumps(said, ensure_ascii=False, separators=(",", ":")).encode()


@dataclass(frozen=True)
class Delivery:
    # sent: the push service took it. gone: the device is no more. later: worth another try. refused: not.
    state: Literal["sent", "gone", "later", "refused"]
    wait: timedelta = timedelta(0)  # what the push service asked for


class PushSender:
    def __init__(self, settings: Settings) -> None:
        self.box = push_box(settings)
        self.contact = _contact(settings.web_app_url)
        # Tests answer for the push services here; otherwise every call goes through the guard.
        self.transport: httpx.AsyncBaseTransport | None = None
        self.resolve: Resolver = resolve_host

    async def send(self, to: PushSubscription, message: PushMessage, *, key: str, now: datetime) -> Delivery:
        service = urlsplit(to.endpoint).hostname  # the rest of the address is a secret
        try:
            body = web_push.encrypt(message.payload(), p256dh=to.p256dh, auth=to.auth)
            headers = {
                "Authorization": web_push.authorization(to.endpoint, private_key=key, contact=self.contact, now=now),
                "Content-Encoding": "aes128gcm",
                "Content-Type": "application/octet-stream",
                "TTL": str(max(0, int(message.lasts.total_seconds()))),
                "Urgency": "high" if message.urgent else "normal",
                "Topic": _topic(message.tag),
            }
            async with asyncio.timeout(AT_MOST_SECONDS):
                status, wait = await self._post(to.endpoint, body, headers)
        except (HostNotFound, httpx.HTTPError, TimeoutError, OSError) as error:  # this server can be offline
            log.info("The push service %s didn't answer (%s).", service, type(error).__name__)
            return Delivery("later")
        except (UnsafeUrl, BadSubscription, httpx.InvalidURL, UnicodeError) as error:  # the last: no host's name
            reason = type(error).__name__
            log.warning("A device's push address (%s) can't be used, so it's removed (%s).", service, reason)
            return Delivery("gone")
        if status in (404, 410):
            return Delivery("gone")
        if status == 429 or status >= 500:
            return Delivery("later", wait)
        if 200 <= status < 300:
            return Delivery("sent")
        log.warning("The push service %s refused a notification (%s).", service, status)
        return Delivery("refused")

    async def _post(self, endpoint: str, body: bytes, headers: dict[str, str]) -> tuple[int, timedelta]:
        transport = self.transport or GuardedTransport(allow_private=False, resolve=self.resolve)
        async with (
            httpx.AsyncClient(timeout=TIMEOUT, transport=transport, follow_redirects=False) as http,
            http.stream("POST", endpoint, content=body, headers=headers) as answer,
        ):
            return answer.status_code, _asked_to_wait(answer.headers.get("retry-after", ""))


def _contact(web_app_url: str) -> str:
    """Apple refuses a server that names no real contact, so a local address won't do."""
    parts = urlsplit(web_app_url)
    public = parts.scheme == "https" and parts.hostname and "." in parts.hostname
    return web_app_url.rstrip("/") if public else PROJECT_URL


def _asked_to_wait(retry_after: str) -> timedelta:
    seconds = int(retry_after) if retry_after.isascii() and retry_after.isdigit() and len(retry_after) < 9 else 0
    return min(timedelta(seconds=seconds), LONGEST_WAIT)


def _topic(tag: str) -> str:
    """At most 32 characters of base64url (RFC 8030 §5.4), and it says nothing to the push service."""
    return web_push.encode(hashlib.sha256(tag.encode()).digest())[:32]
