import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from src.schemas.common import ApiModel
from src.services.undo_marks import TOGETHER


class UndoIn(ApiModel):
    """The actions of one line: a receipt row's (or an away action's) `undo.actionIds`."""

    action_ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=TOGETHER)]


class UndoerOut(ApiModel):
    id: uuid.UUID | None  # null once their account is gone
    name: str


class UndoResultOut(ApiModel):
    """`undone`: it's back the way it was. `kept`: it changed since, or can't be put back any more, so nothing
    was touched, and it isn't offered again. `failed`: not now (the app didn't answer); it stays offered."""

    action_id: uuid.UUID
    state: Literal["undone", "kept", "failed"]
    detail: str | None = None


class UndoOut(ApiModel):
    """What came of each, in the order asked. `by` and `at`: who really undid it last, and when (someone else
    may have been first); null when nothing was settled."""

    results: list[UndoResultOut]
    by: UndoerOut | None = None
    at: datetime | None = None


class UndoOfferOut(ApiModel):
    """What can still be undone, newest first. `removes`: the files that would go away, because the bot made
    them; people are asked first."""

    action_ids: list[uuid.UUID]
    removes: list[str]


class UndoneOut(ApiModel):
    """How many were undone (0: they changed since, so they stay), and by whom."""

    count: int
    by: UndoerOut
    at: datetime
    detail: str | None = None
