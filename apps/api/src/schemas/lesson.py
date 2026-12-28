import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field

from src.models.lesson import LESSON_CHARS, LessonSignal
from src.schemas.common import ApiModel

ShownStatus = Literal["suggested", "kept", "declined", "replaced", "removed"]


class ReplacedLessonOut(ApiModel):
    """A kept lesson that says the opposite: the card shows both."""

    id: uuid.UUID
    text: str
    for_everyone: bool


class ReplacesOut(ApiModel):
    """What a yes takes the place of, by whose chats it's for. In your own chats everyone's stays, and yours counts."""

    everyone: list[ReplacedLessonOut]
    own: list[ReplacedLessonOut]


class LessonOut(ApiModel):
    """One sentence a bot works by, or is asking to (ADR 0062), as the person asking may see it."""

    id: uuid.UUID
    bot_id: uuid.UUID
    status: ShownStatus
    # Empty: it's another member's own by now, and their business.
    text: str
    signal: LessonSignal  # what the person did: told | denied | edited | undone
    about: str  # what kind of action that was: "Send an email"
    for_everyone: bool  # else only in the chats of the person who taught it
    taught_by: uuid.UUID | None  # who corrected the bot (null: their account is gone)
    thread_id: uuid.UUID | None  # where; only for the person who taught it
    created_at: datetime
    answered_at: datetime | None
    changed_by: uuid.UUID | None  # who changed its words, or removed it
    changed_at: datetime | None
    didnt_stick: bool  # the bot was corrected for this again since
    replaces: ReplacesOut  # nothing for one that's kept, or that isn't yours to answer or change
    can_answer: bool  # you corrected the bot, so the card asks you
    can_change: bool  # reword, remove or put back
    can_teach_everyone: bool


class LessonRoomOut(ApiModel):
    lessons: int
    most_lessons: int
    characters: int
    most_characters: int


class LessonRoomsOut(ApiModel):
    """How much room its lessons take: everyone's, and yours for your own chats. Neither takes from the other."""

    everyone: LessonRoomOut
    own: LessonRoomOut


class LessonPeriodOut(ApiModel):
    """How often people corrected the bot in one month. `actions`: what a person was asked about, undid, or what
    surely changed something outside BotDesk. `corrected`: those they changed, refused or undid."""

    since: datetime
    until: datetime
    actions: int
    corrected: int


class BotLessonsOut(ApiModel):
    """The bot's page: what it was taught for everyone, and by you for your own chats. `now`: the last 30 days, and
    `before`: its first 30, once that's another month. Each only from 10 actions on: fewer say nothing."""

    kept: list[LessonOut]
    gone: list[LessonOut]  # removed or replaced in the last 30 days: each can be put back
    room: LessonRoomsOut
    before: LessonPeriodOut | None
    now: LessonPeriodOut | None


class SeenLessonIn(ApiModel):
    """A lesson in the words the person read."""

    id: uuid.UUID
    text: str = Field(max_length=LESSON_CHARS)


class LessonAnswerIn(ApiModel):
    """`remember` keeps it, from the bot's next task on; it also takes back a "just once", a removal, and being
    replaced. `just-once` keeps nothing."""

    answer: Literal["remember", "just-once"]
    text: str | None = Field(default=None, max_length=LESSON_CHARS)  # your words instead
    for_everyone: bool | None = None  # left out: as the card had it
    replaces: list[SeenLessonIn] = Field(default_factory=list, max_length=20)  # what it takes the place of, as shown
    keep_both: bool = False  # what it seemed to take the place of stays too: they say different things
    drop: list[uuid.UUID] = Field(default_factory=list, max_length=20)  # kept ones that make way for it


class LessonPatchIn(ApiModel):
    text: str = Field(min_length=1, max_length=LESSON_CHARS)
