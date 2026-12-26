"""When a person corrected a bot (ADR 0062), read from what is recorded anyway: an approval they changed or refused
with a note, an action they undid. No model decides this, and a run nobody corrected costs nothing.

The fourth signal, a person telling the bot outright how to work, the bot passes on itself (`told`): it quotes their
words, which must really be in what they wrote."""

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Select, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import as_utc
from src.models import Approval, Lesson, Message, Run, ToolExecution, User
from src.models.lesson import LessonSignal
from src.plugins.registry import RegisteredTool
from src.runtime.checking.record import ToolOf, action_of
from src.runtime.corrections import changed_lines, kind_of

# Which of a run's signals counts first: the plainer a person's own words, the higher.
ORDER: tuple[LessonSignal, ...] = ("told", "denied", "edited", "undone")
SAID_CHARS = 1000
_WORD = re.compile(r"[\w%$€£]+(?:[.,:/@'-][\w%$€£]+)*")
FEW_WORDS = 3  # fewer than this could be in any message


@dataclass(frozen=True)
class Correction:
    """One thing a person did to a bot's work."""

    signal: LessonSignal
    person_id: uuid.UUID
    person: str
    at: datetime
    about: str  # the action, as the person read it: "Send an email"
    kind: str = ""  # the same in BotDesk's own words: a page or an app may have named the action
    did: str = ""  # what exactly the bot was to do, or did; it may repeat what the bot read
    note: str = ""  # what they wrote
    changed: tuple[str, ...] = ()  # and what they changed, in lines


@dataclass(frozen=True)
class Corrected:
    """All one person did in a run. `read_outside`: the bot had text from outside, so its own words prove nothing."""

    corrections: tuple[Correction, ...]
    read_outside: bool

    @property
    def main(self) -> Correction:
        return min(self.corrections, key=lambda each: ORDER.index(each.signal))


async def was_corrected(db: AsyncSession, run_id: uuid.UUID) -> bool:
    """Whether there's anything to look at: one cheap question at the end of every run."""
    told = exists().where(Lesson.run_id == run_id, Lesson.status == "writing")
    return bool(await db.scalar(select(or_(told, _decided(run_id).exists(), _undone(run_id).exists()))))


async def corrections(db: AsyncSession, run: Run, tool_of: ToolOf, *, told: Lesson | None = None) -> Corrected | None:
    """What one person did: the one with the plainest signal, when several corrected the same run."""
    outside = run.tainted or run.has_read
    found: list[Correction] = []
    if told is not None and told.said and told.taught_by is not None:
        name = await db.scalar(select(User.name).where(User.id == told.taught_by))
        found.append(Correction("told", told.taught_by, name or "", as_utc(told.created_at), "", note=told.said))
    for approval, name in (await db.execute(_decided(run.id))).all():
        found.append(_of_approval(approval, name, tool_of(approval.tool_name), only_theirs=outside))
    for call, name in (await db.execute(_undone(run.id))).all():
        assert call.undo_by is not None  # that's how it was found
        tool = tool_of(call.tool_name)
        action, kind = action_of(call, tool), kind_of(tool, call.risk)
        at = as_utc(call.undo_at or call.created_at)
        found.append(Correction("undone", call.undo_by, name, at, action.title, kind=kind, did=action.label))
    if not found:
        return None
    who = min(found, key=lambda each: (ORDER.index(each.signal), -each.at.timestamp())).person_id
    theirs = sorted((each for each in found if each.person_id == who), key=lambda each: each.at)
    return Corrected(tuple(theirs), read_outside=outside)


def _decided(run_id: uuid.UUID) -> Select[Approval, str]:
    with_a_note = and_(Approval.status == "denied", func.trim(func.coalesce(Approval.note, "")) != "")
    return (
        select(Approval, User.name)
        .join(User, User.id == Approval.decided_by)
        .where(Approval.run_id == run_id, or_(Approval.status == "edited", with_a_note))
        .order_by(Approval.decided_at, Approval.id)
    )


def _undone(run_id: uuid.UUID) -> Select[ToolExecution, str]:
    return (
        select(ToolExecution, User.name)
        .join(User, User.id == ToolExecution.undo_by)
        .where(ToolExecution.run_id == run_id, ToolExecution.undo_state == "undone")
        .order_by(ToolExecution.undo_at, ToolExecution.id)
    )


def _of_approval(approval: Approval, name: str, tool: RegisteredTool | None, *, only_theirs: bool) -> Correction:
    assert approval.decided_by is not None  # joined on it
    changed: Sequence[str] = ()
    if approval.status == "edited":
        after = approval.final_args or approval.args
        changed = changed_lines(approval.args, after, only_theirs=only_theirs, named_by_us=tool is not None)
    return Correction(
        "denied" if approval.status == "denied" else "edited",
        approval.decided_by,
        name,
        as_utc(approval.decided_at or approval.created_at),
        approval.title,
        kind=kind_of(tool, approval.risk),
        did=approval.summary,
        note=(approval.note or "").strip(),
        changed=tuple(changed),
    )


# Told outright


async def who_wrote(db: AsyncSession, run: Run, words: str) -> uuid.UUID | None:
    """Who wrote these words to the bot in this run: in the message it answers, in one that reached it on the way,
    or in the note of an approval. None: nobody did, so they can't become a lesson."""
    quoted = _plain(words)
    if len(quoted.split()) < FEW_WORDS:
        return None
    read_on_the_way = select(Run.trigger_message_id).where(Run.taken_by_run_id == run.id)
    messages = await db.scalars(
        select(Message)
        .where(or_(Message.id == run.trigger_message_id, Message.id.in_(read_on_the_way)))
        .where(Message.author_type == "user")
    )
    for message in messages:
        text = " ".join(str(part.get("text", "")) for part in message.parts if part.get("type") == "text")
        if quoted in _plain(text):
            return message.author_id
    notes = await db.execute(select(Approval.note, Approval.decided_by).where(Approval.run_id == run.id))
    return next((who for note, who in notes if who is not None and note and quoted in _plain(note)), None)


def _plain(text: str) -> str:
    """The words alone, so that a comma or a capital the bot left out doesn't matter; "10%" and "2.50" stay whole."""
    return " ".join(_WORD.findall(text.lower().replace("\u2019", "'")))


async def tell(db: AsyncSession, run: Run, *, person_id: uuid.UUID, words: str) -> Lesson:
    """Keep what they said until the run ends; then BotDesk writes the sentence and asks. Said twice in one run,
    it's one question about both. Somebody else's words are left out of it: the question is the first one's."""
    said = " ".join(words.split())[:SAID_CHARS]
    lesson = await db.scalar(select(Lesson).where(Lesson.run_id == run.id))
    if lesson is None:
        lesson = Lesson(
            org_id=run.org_id,
            bot_id=run.bot_id,
            run_id=run.id,
            thread_id=run.thread_id,
            signal="told",
            taught_by=person_id,
            said=said,
        )
        db.add(lesson)
        await db.flush()
    elif lesson.status == "writing" and lesson.taught_by == person_id and said not in (lesson.said or ""):
        lesson.said = f"{lesson.said} {said}"[:SAID_CHARS]
    return lesson
