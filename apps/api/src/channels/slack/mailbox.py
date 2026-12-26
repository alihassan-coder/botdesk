"""Slack's calls as letters: the way in for a server that sleeps and can't hold a line open (ADR 0063).

A small route of the web app takes the call and puts it into a queue as it came. It opens no database, so all it can
tell is whether the address is one of ours; `apps/web/src/lib/slack-mailbox.ts` makes and checks the same address, and
both tests hold the same example. Who really wrote it is looked at here: Slack signs each call."""

import hashlib
import hmac
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from urllib.parse import parse_qs

from src.channels.base import Envelope

PURPOSE = "botdesk:slack-mailbox:v1"
SIGNED_WITHIN = 300.0  # seconds between Slack's signature and the call arriving; how long it lay in the queue is fine


@dataclass(frozen=True)
class Letter:
    address: str
    body: bytes = field(repr=False)  # exactly as it came: one byte changed, and the signature is wrong
    signature: str = field(repr=False)
    signed_at: str  # Slack's own header, part of what it signs
    arrived_at: float  # when the route took it, in seconds


def address(secret: str, org_id: uuid.UUID) -> str:
    """Stands at the end of the address in the organization's Slack app. It's no secret worth much: a letter still has
    to be signed. It keeps strangers from filling the queue."""
    proof = hmac.new(secret.encode(), f"{PURPOSE}:{org_id.hex}".encode(), hashlib.sha256).hexdigest()[:32]
    return f"{org_id.hex}.{proof}"


def whose(secrets: Sequence[str], given: str) -> uuid.UUID | None:
    """The organization, if one of these secrets made this address (an old SECRET_KEY's still count)."""
    try:
        org_id = uuid.UUID(hex=given.partition(".")[0])
    except ValueError:
        return None
    ours = any(hmac.compare_digest(address(secret, org_id).encode(), given.encode()) for secret in secrets)
    return org_id if ours else None


def is_signed(letter: Letter, signing: str) -> bool:
    try:
        late = abs(letter.arrived_at - int(letter.signed_at))
    except ValueError:
        return False
    if late > SIGNED_WITHIN:
        return False
    said = b"v0:" + letter.signed_at.encode() + b":" + letter.body
    right = f"v0={hmac.new(signing.encode(), said, hashlib.sha256).hexdigest()}"
    return hmac.compare_digest(right.encode(), letter.signature.encode())


def opened(letter: Letter, app_id: uuid.UUID) -> Envelope | None:
    """The same envelope that a line would have brought: an event comes as JSON, a press as a form with JSON in it."""
    try:
        text = letter.body.decode()
        pressed = parse_qs(text).get("payload") if text.startswith("payload=") else None
        body = json.loads(pressed[0] if pressed else text)
    except (ValueError, RecursionError):
        return None
    if not isinstance(body, dict):
        return None
    if pressed:
        return Envelope(app_id, "interactive", body)
    return Envelope(app_id, "events_api", body) if body.get("type") == "event_callback" else None
