"""What BotDesk needs from a messaging app, and the one door everything from there goes through (ADR 0063).

    Slack ── a line we hold open ─┐
                                  ├─ Envelope ─→ Door.receive ─→ who is this? ─→ a chat
    Slack ── a mailbox ───────────┘

An **Envelope** is one thing the app delivered. The door doesn't know which way it came. Behind the door, `Reads`
says what's in it (`Said`, `Pressed`, `Left`), and `Channel` says things back. Neither knows about threads, members or
approvals: who may do what is BotDesk's own, and the same for every app."""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

# What came in


@dataclass(frozen=True)
class Envelope:
    """One delivery, however it came. `kind` and `body` are the app's own; `app_id` is our row for it."""

    app_id: uuid.UUID
    kind: str
    body: Mapping[str, Any] = field(repr=False)  # people's words: never in a log


@dataclass(frozen=True)
class Sender:
    """Who did it, by ids that nobody can choose or change. Names are only shown back to that person."""

    user_id: str
    team_id: str
    # Some part of the delivery names another workspace than the app's: they belong to another company.
    foreign: bool = False
    shown_name: str = field(default="", repr=False)


@dataclass(frozen=True)
class TheirFile:
    """A file somebody sent there. `trouble`: why it can't be fetched, in words for them."""

    id: str
    name: str = field(repr=False)
    size: int
    content_type: str | None
    url: str = field(repr=False)
    trouble: str | None = None


@dataclass(frozen=True)
class Said:
    sender: Sender
    chat_id: str
    message_id: str
    thread_id: str | None  # None: a new message, in no thread
    text: str = field(repr=False)
    at: datetime
    files: Sequence[TheirFile] = ()
    # Somebody else's words came along (a forwarded message). They were left out, and the person is told.
    left_out: bool = False


@dataclass(frozen=True)
class Pressed:
    sender: Sender
    chat_id: str
    message_id: str  # the message the button is on
    thread_id: str | None
    action: str
    value: str
    at: datetime


@dataclass(frozen=True)
class Left:
    """The app was removed there, or its key was made worthless."""

    why: str


Incoming = Said | Pressed | Left


class Door(Protocol):
    async def receive(self, envelope: Envelope) -> None:
        """Returns once whatever had to be saved is saved: only then may the app be told "got it". Raises when it
        couldn't be, and then nobody confirms it. A repeat is as good as the first."""
        ...


# What goes out

MOST_IN_WORDS = 2_000  # characters, which every app takes in one message


@dataclass(frozen=True)
class Address:
    chat_id: str
    thread_id: str | None = None


@dataclass(frozen=True)
class Button:
    label: str
    action: str = ""
    value: str = ""
    url: str | None = None
    look: str | None = None  # "primary", "danger"


@dataclass(frozen=True)
class Field:
    """One thing a card asks about: what it's called, and what it is. Shown apart, so that a value with line breaks
    can't pass for the next field."""

    name: str
    value: str = field(repr=False)


@dataclass(frozen=True)
class Text:
    """A bot's words, in ordinary Markdown."""

    text: str = field(repr=False)
    by: str | None = None  # the bot's name; None: BotDesk itself says it
    hint: str = ""  # a small line under it, from BotDesk
    plain: bool = False  # letter for letter, not Markdown: the app refused the formatted answer
    everywhere: bool = False  # also outside its thread: an answer that comes back by itself


@dataclass(frozen=True)
class Document:
    name: str
    data: bytes = field(repr=False)
    by: str | None = None


@dataclass(frozen=True)
class Card:
    """BotDesk's own words with buttons. Everything on it is shown as plain text, letter for letter."""

    title: str
    lines: Sequence[str] = field(default=(), repr=False)  # under the fields
    buttons: Sequence[Button] = ()
    fields: Sequence[Field] = field(default=(), repr=False)

    @property
    def in_words(self) -> Text:
        """The last thing to try when the app doesn't take the card, whose button may be the reason: a sentence, and
        the address to open written out. What only a button here can do is left out."""
        where = [f"{each.label}: {each.url}" for each in self.buttons if each.url]
        return Text("\n".join([self.title, *where, *self.lines])[:MOST_IN_WORDS], plain=True)


class ChannelError(Exception):
    """The app over there didn't do what we asked. The message is safe to log: never a key, never people's words."""


class NotSent(ChannelError):
    """It never got there: try again."""


class MaybeSent(ChannelError):
    """Nobody can say. Look for it before trying again."""


class Wait(ChannelError):
    def __init__(self, seconds: float) -> None:
        super().__init__(f"Asked to wait {seconds:.0f} seconds.")
        self.seconds = seconds


class Gone(ChannelError):
    """The app was removed or its key no longer works: nothing gets through until a person does something."""


class Refused(ChannelError):
    """This can't be shown or done there, however often we ask."""

    def __init__(self, code: str) -> None:
        super().__init__(f"Refused: {code}.")
        self.code = code


class NoSuchChat(Refused):
    """The key that answers doesn't know this conversation."""


@dataclass(frozen=True)
class Upload:
    """A file handed over but not yet shown: `file_id` is saved before it's finished, which works once."""

    file_id: str


class Channel(Protocol):
    """One messaging app, as the app of one organization. Knows its API and nothing else.

    `send`, `edit` and `finish` raise the five errors above, and the outbox decides by them."""

    def fitting(self, text: str) -> tuple[str, bool]:
        """An answer as one message can show it, and whether that's all of it: what's left out is named there."""
        ...

    def plain_pieces(self, text: str) -> list[str]:
        """The same answer without formatting, each piece one message (`Text.plain`): for when it was refused."""
        ...

    async def send(self, to: Address, what: Text | Card, mark: str) -> str:
        """Its id there. `mark` travels along unseen, for `find`."""
        ...

    async def find(self, to: Address, mark: str, since: datetime) -> str | None:
        """The message with this mark, or the one that shows this uploaded file. None: it isn't there."""
        ...

    async def edit(self, to: Address, message_id: str, what: Text | Card) -> None: ...

    async def take_away(self, to: Address, message_id: str) -> None: ...

    async def hand_over(self, what: Document) -> Upload:
        """Gives them the file without showing it to anybody. Can be repeated: what isn't finished is forgotten."""
        ...

    async def finish(self, to: Address, upload: Upload, what: Document) -> None:
        """Shows the file in the thread. Works once: `Refused` after that, or when it never got there."""
        ...

    async def fetch(self, file: TheirFile, most: int) -> bytes:
        """A file somebody sent. `Refused` when it's larger than `most` or kept elsewhere."""
        ...

    async def missed(self, at: Address, since: datetime) -> list[Envelope]:
        """What was written since then in one conversation, or in one thread of it, oldest first. The other threads
        of a conversation aren't in it. Nothing when it isn't there."""
        ...

    async def read_again(self, to: Address, message_id: str) -> Envelope | None:
        """One message as it is now; None when it's gone."""
        ...


class Reads(Protocol):
    def read(self, envelope: Envelope, *, team_id: str, own_user_id: str) -> Incoming | None:
        """What's in it, or None for everything we don't handle: edits, other apps, other places."""
        ...

    def for_another_app(self, envelope: Envelope, *, own_app_id: str) -> bool:
        """The delivery says which app it's for, and it isn't this one. False when either isn't known."""
        ...
