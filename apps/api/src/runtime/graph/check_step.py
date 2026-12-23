"""Between a run's answer and saving it (ADR 0041): another AI looks at the work, the bot gets one chance
to correct its words, and the reply takes its receipt along.

    call_model / desktop_turn → check_answer ─┬─ nothing to fix ─────────────→ save_reply
                                              └─ a real problem, once ─→ call_model ─→ check_answer → save_reply
                                                                         (no tools: `correcting.py`)

The answer is never lost over its check. Whatever goes wrong here saves it as it is, with what BotDesk knows
by itself, and a run that fails, runs out of time or is stopped while its answer was sent back gets that first
answer back (`answer_to_keep`, used by the runner). A local agent's run has one turn, so its answer isn't sent back:
the receipt says what was found, with a message people can send to have it fixed.

Safe to run again, as every node: a restart in the middle checks once more.
"""

import logging
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import partial
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage, message_to_dict, messages_from_dict
from langgraph.runtime import Runtime
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import utcnow
from src.models import Bot, Message, Run
from src.models.desktop import is_local_agent_model
from src.runtime.chat_model import ModelPrice, ModelUnavailable
from src.runtime.checking.checker import Checked, CheckFailed, Finding, Tokens, Work, check_prompt, check_work
from src.runtime.checking.choose import CheckerChoice
from src.runtime.checking.connected import MAX_CALLS, calls_so_far, record_check
from src.runtime.checking.receipt import Verdict, receipt, source_findings
from src.runtime.checking.record import Action, actions_of, worth_checking
from src.runtime.checking.sources import SourceCheck, check_sources
from src.runtime.checking.who_may_check import who_may_check
from src.runtime.graph.context import FROM_PERSON, _toolset
from src.runtime.graph.correcting import CORRECT_REQUEST, SENT_BACK, is_correcting
from src.runtime.graph.deps import RunDeps
from src.runtime.graph.state import RunState
from src.runtime.prompt import OWN_NOTE, TASK_RESULTS_OPEN
from src.runtime.skills import READ_SKILL
from src.services import pricing, run_service, trust_service, usage_service

logger = logging.getLogger(__name__)

CHECK_NODE = "check_answer"
SAVE_NODE = "save_reply"
CHECK_SECONDS = 45.0  # for one look, whoever ends up looking
CHECKERS_ASKED = 2  # the second only when the first's provider turned the call away: one check per answer
FIX_NEEDS_SECONDS = 60.0  # less left than this and the answer isn't sent back
SAVING_NEEDS_SECONDS = 15.0  # always left over for saving the reply
EARLIER_LINES = 6  # of the chat, for the checker to understand the request
NOT_CHECKED = "This was saved before another AI could check it."

DONE = "done"


@dataclass(frozen=True)
class _Looked:
    """What one pass over the answer found."""

    findings: list[Finding]
    solved: frozenset[int] = frozenset()
    checker: CheckerChoice | None = None  # None: nobody looked
    note: str | None = None
    offer: CheckerChoice | None = None  # who could look instead, if an owner or admin said yes


@dataclass(frozen=True)
class _Done:
    """What the run did and read, as BotDesk itself knows it: the ground for its receipt."""

    actions: list[Action]
    sources: SourceCheck
    worth: bool  # for another AI to look at
    checks_on: bool
    bot_name: str

    def receipt(self, verdict: Verdict) -> dict[str, Any] | None:
        return receipt(self.actions, self.sources, verdict, bot_name=self.bot_name)


async def check_answer(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    deps = runtime.context
    try:
        return await _check(state, deps)
    except Exception:
        logger.exception("Couldn't check the answer of run %s; saving it as it is", deps.run_id)
        return _first_answer(state) or await _unchecked(state, deps, note=NOT_CHECKED)


async def answer_to_keep(state: RunState, deps: RunDeps, waiting_at: Sequence[str] = ()) -> RunState | None:
    """What brings back an answer that was already written: the one sent back to be corrected, with its receipt,
    or the one whose check never ended, or that was about to be saved (`waiting_at`: the nodes the run stopped
    before). None: there's none."""
    if first := _first_answer(state):
        return first
    if not state.get("reply", "").strip():
        return None
    if CHECK_NODE in waiting_at:
        return await _unchecked(state, deps, note=NOT_CHECKED)
    if SAVE_NODE in waiting_at:  # checked, and cut off before it was in the chat: as it is, with its receipt
        return {"check": {"state": DONE}}
    return None


def _first_answer(state: RunState) -> RunState | None:
    if not is_correcting(state):
        return None
    before = state["check"]
    return {
        "check": {"state": DONE},
        "reply": before["firstAnswer"],
        "receipt": before["receipt"],
        "pending_calls": [],
        "answer_again": False,
    }


async def _unchecked(state: RunState, deps: RunDeps, *, note: str | None) -> RunState:
    """The answer as it is, with what BotDesk knows by itself: an email that isn't in Sent is said so, also
    when no other AI got to look. `note` says why none did, where one should have."""
    sealed = None
    try:
        done = await _what_was_done(state, deps)
        await _take_trust_back(deps, done.actions, [])
        wanted = done.worth and done.checks_on
        sealed = done.receipt(Verdict(open=source_findings(done.sources), note=note if wanted else None))
    except Exception:
        logger.exception("Couldn't write the receipt of run %s", deps.run_id)
    return {"check": {"state": DONE}, "receipt": sealed}


async def _what_was_done(state: RunState, deps: RunDeps) -> _Done:
    async with deps.sessionmaker() as db:
        bot = await db.get(Bot, deps.bot_id)
        unattended = await _unattended(db, deps)
    tools = await _toolset(deps)
    async with deps.sessionmaker() as db:
        actions = await actions_of(db, deps.run_id, lambda name: tools.get(name) or deps.registry.get(name))
    worth = worth_checking(actions, unattended=unattended)
    return _Done(
        actions=actions,
        sources=_sources(state, state.get("reply", ""), actions) if worth else SourceCheck(),
        worth=worth,
        checks_on=bot is not None and bot.checks_enabled,
        bot_name=state.get("bot_name", "") or "The bot",
    )


async def _check(state: RunState, deps: RunDeps) -> RunState:
    reply = state.get("reply", "")
    if not reply.strip():
        # Nothing to say after the check, or it wanted to act again: the first answer stands. A run that never
        # said a word has no answer to check, but may have done something.
        return _first_answer(state) or await _unchecked(state, deps, note=None)
    done = await _what_was_done(state, deps)
    mine = source_findings(done.sources)
    # A local agent's work isn't sent back by itself: that would be a second turn on someone's plan.
    by_message = is_local_agent_model(state.get("model_id", ""))
    if not done.worth or not done.checks_on:
        await _take_trust_back(deps, done.actions, [])
        return {"check": {"state": DONE}, "receipt": done.receipt(Verdict(open=mine, ask_by_message=by_message))}

    if is_correcting(state):
        return {"check": {"state": DONE}, "receipt": done.receipt(await _second_look(state, deps, done, mine))}
    looked = await _look(state, deps, _work(state, done))
    await _take_trust_back(deps, done.actions, looked.findings)
    findings = [*looked.findings, *_not_said_yet(mine, looked.findings)]
    first = done.receipt(
        Verdict(checker=looked.checker, note=looked.note, open=findings, offer=looked.offer, ask_by_message=by_message)
    )
    if not findings or not _may_fix(state, deps):
        return {"check": {"state": DONE}, "receipt": first}
    return await _send_back(state, deps, findings, looked.checker, first)


async def _take_trust_back(deps: RunDeps, actions: Sequence[Action], findings: Sequence[Finding]) -> None:
    """An action that turned out wrong isn't one the bot may go on doing by itself (ADR 0041 §3): looked up
    and not what was asked, or the checker says so. Only ever takes trust away, and never costs the reply."""
    wrong = {finding.action_id: finding.problem for finding in findings if finding.action_id}
    for action in actions:
        if action.confirmation and action.confirmation.get("state") == "not_confirmed":
            wrong[action.execution_id] = str(action.confirmation.get("detail") or "")
    if not wrong:
        return
    try:
        async with deps.sessionmaker() as db:
            for execution_id, detail in wrong.items():
                await trust_service.lost_trust(
                    db, deps.bot_id, tool_execution_id=uuid.UUID(execution_id), reason="found-wrong", detail=detail
                )
            await db.commit()
    except Exception:
        logger.exception("Couldn't take back what run %s's actions had earned", deps.run_id)
        return
    deps.reporter.announce()


# Looking


async def _look(state: RunState, deps: RunDeps, work: Work) -> _Looked:
    """Ask the best checker who may read this work, and the next best if its provider turns the call away."""
    may = await who_may_check(deps, state.get("model_id", ""))
    chosen, note = may.chosen, None
    if may.kept_from:
        note = f"{may.kept_from.name} wasn't asked to check this: it may hold something read on a member's computer."
    if chosen.ready:
        await _tell(state, deps, "checking")
    until = time.monotonic() + CHECK_SECONDS
    for choice in chosen.ready[:CHECKERS_ASKED]:
        try:
            checked = await _ask(deps, choice, work, until=until)
        except CheckFailed as failed:
            logger.info("Run %s: %s couldn't check the answer: %s", deps.run_id, choice.model_id, failed)
            note = note or f"{choice.name} was asked to check this, but {failed}."
            if failed.unreached:
                continue
            break
        return _Looked(checked.findings, checked.solved, choice, offer=chosen.offer)
    return _Looked([], note=note, offer=chosen.offer)


async def _ask(deps: RunDeps, choice: CheckerChoice, work: Work, *, until: float) -> Checked:
    seconds = min(until - time.monotonic(), _seconds_left(deps) - SAVING_NEEDS_SECONDS)
    if seconds < 1:
        raise CheckFailed("there was no time left")
    async with deps.sessionmaker() as db:
        if await calls_so_far(db, deps.run_id) >= MAX_CALLS:
            raise CheckFailed("this task had its share of checks")
    try:
        model = await deps.model_for(choice.model_id)
    except ModelUnavailable as error:
        raise CheckFailed("its key doesn't work", unreached=True) from error
    price = await deps.price_for(choice.model_id)
    await _within_budget(deps, price, work)
    return await check_work(model, work, seconds=seconds, spent=partial(_spent, deps, price))


async def _within_budget(deps: RunDeps, price: ModelPrice, work: Work) -> None:
    chars = sum(len(str(message.content)) for message in check_prompt(work))  # what's sent, not all that was read
    async with deps.sessionmaker() as db:
        stop = await usage_service.budget_stop(
            db,
            org_id=deps.org_id,
            bot_id=deps.bot_id,
            estimate_usd=pricing.estimate_usd(price.pricing, chars),
            now=utcnow(),
        )
    if stop:
        raise CheckFailed("this month's budget is used up")


async def _spent(deps: RunDeps, price: ModelPrice, tokens: Tokens) -> None:
    async def save() -> None:
        async with deps.sessionmaker() as db:
            await record_check(
                db, org_id=deps.org_id, bot_id=deps.bot_id, run_id=deps.run_id, price=price, tokens=tokens
            )

    await deps.unstoppable(save())


def _seconds_left(deps: RunDeps) -> float:
    return deps.limits.max_seconds - (time.monotonic() - deps.started_at)


def _work(state: RunState, done: _Done, *, found_before: Sequence[Finding] = ()) -> Work:
    lines = [*state.get("history", [])]
    earlier = "\n\n".join(
        f"{done.bot_name if line['fromThisBot'] else line.get('author') or 'The person'}: {line['text']}"
        for line in lines[-1 - EARLIER_LINES : -1]
    )
    # Only a person's own words are a request. What teammates handed back can hold a web page's.
    turns = [message for message in messages_from_dict(state.get("turns", [])) if isinstance(message, HumanMessage)]
    sent_since = [str(message.content) for message in turns if message.additional_kwargs.get(FROM_PERSON)]
    teammates = [str(message.content) for message in turns if str(message.content).startswith(TASK_RESULTS_OPEN)]
    return Work(
        bot_name=done.bot_name,
        request="\n\n".join([*map(_request, lines[-1:]), *sent_since]),
        earlier=earlier,
        instructions=state.get("instructions", ""),
        answer=state.get("reply", ""),
        actions=done.actions,
        sources=done.sources,
        today=f"{utcnow():%A, %d %B %Y}",
        found_before=found_before,
        teammates="\n\n".join(teammates),
    )


def _request(line: dict[str, Any]) -> str:
    text = str(line["text"])
    if line.get("authorType") != "bot":
        return text
    return f"(Asked by another bot, {line.get('author') or 'a teammate'}:)\n{text}"


def _sources(state: RunState, reply: str, actions: Sequence[Action]) -> SourceCheck:
    """The reply's links, quotes and numbers against what the run read. What it was told isn't proof but no
    invention either: the chat, its instructions, what teammates handed back and what its skills say. Where a
    local agent did a part (also one a backup model took over from), BotDesk didn't see all that was read."""
    given = [
        *_told(state),
        *(str(line["text"]) for line in state.get("history", [])),
        state.get("instructions", ""),
        state.get("summary") or "",
        *state.get("memories", []),
    ]
    return check_sources(
        reply,
        [action.as_record() for action in actions if action.worked],
        given="\n".join(given),
        sees_everything=not (
            is_local_agent_model(state.get("model_id", "")) or any(action.local for action in actions)
        ),
        this_year=utcnow().year,
    )


def _told(state: RunState) -> list[str]:
    """What reached the bot while it worked without a tool record: messages sent meanwhile, teammates'
    answers and its skills. (Not other tools' answers: those are weighed by where they came from. And not
    BotDesk's own notes: the one that says a link was invented holds that link.)"""
    return [
        text
        for message in messages_from_dict(state.get("turns", []))
        if (text := str(message.content))
        and not text.startswith(OWN_NOTE)
        and (isinstance(message, HumanMessage) or (isinstance(message, ToolMessage) and message.name == READ_SKILL))
    ]


async def _unattended(db: AsyncSession, deps: RunDeps) -> bool:
    """A routine or a trigger started it: nobody asked just now, so nobody may be reading along."""
    author = select(Message.author_type).join(Run, Run.trigger_message_id == Message.id).where(Run.id == deps.run_id)
    return await db.scalar(author) == "system"


# Fixing


def _may_fix(state: RunState, deps: RunDeps) -> bool:
    """Not at the run's limit, where its tools are off, nor after Continue, whose words join a message people
    have already read: a new answer would take those back."""
    if state.get("limit_stop") or state.get("continued"):
        return False
    return not is_local_agent_model(state.get("model_id", "")) and _seconds_left(deps) >= FIX_NEEDS_SECONDS


async def _send_back(
    state: RunState, deps: RunDeps, findings: list[Finding], checker: CheckerChoice | None, first: dict[str, Any] | None
) -> RunState:
    async with deps.sessionmaker() as db:
        await run_service.give_free_step(db, deps.run_id)  # the check's idea, not the bot's
    await _tell(state, deps, "fixing", checker)
    reply = state.get("reply", "")
    by_checker = checker is not None and any(finding.by == "checker" for finding in findings)
    who = f"{checker.name} from {checker.company}" if checker and by_checker else "BotDesk"
    points = "\n".join(
        f"{number}. {finding.title}: {finding.problem}."
        + (f" (Shown by: {finding.evidence})" if finding.evidence else "")
        for number, finding in enumerate(findings, 1)
    )
    return {
        "check": {
            "state": SENT_BACK,
            "firstAnswer": reply,
            "findings": [finding.as_json() for finding in findings],
            "checker": checker.as_json() if checker else None,
            "receipt": first,
        },
        "reply": "",
        "answer_again": False,
        "turns": [
            *state.get("turns", []),
            message_to_dict(AIMessage(content=reply)),
            message_to_dict(HumanMessage(content=CORRECT_REQUEST.format(who=who, findings=points))),
        ],
    }


async def _second_look(state: RunState, deps: RunDeps, done: _Done, mine: list[Finding]) -> Verdict:
    """After the bot's one chance: what it corrected, what stays, and what nobody looked at again."""
    before, reply = state["check"], state.get("reply", "")
    earlier = [Finding.from_json(finding) for finding in before["findings"]]
    asked = [finding for finding in earlier if finding.by == "checker"]
    checker = CheckerChoice.from_json(before["checker"]) if before.get("checker") else None

    was_mine = {finding.key for finding in earlier if finding.by == "botdesk"}
    still_mine = {finding.key for finding in mine}
    ours = Verdict(
        found_by=checker,
        note=None if checker else (before.get("receipt") or {}).get("note"),
        stayed=[finding for finding in mine if finding.key in was_mine],  # in today's words: it may be less now
        open=[finding for finding in mine if finding.key not in was_mine],
        fixed=[
            finding
            for finding in earlier
            if finding.by == "botdesk" and finding.key not in still_mine and finding.key not in reply
        ],
    )
    if reply.split() == str(before["firstAnswer"]).split():  # the first look was at this very answer
        return replace(ours, checker=checker, kept=asked)

    looked = await _look(state, deps, _work(state, done, found_before=asked))
    await _take_trust_back(deps, done.actions, looked.findings)
    if looked.checker is None:
        note = looked.note
        if checker:
            note = f"{checker.name} checked the first answer. {done.bot_name} changed it, and nobody looked again."
        return replace(ours, note=note, unsure=asked, offer=looked.offer)
    # Called solved and found again under the same name: not solved.
    again = {finding.title.casefold() for finding in looked.findings}
    solved = [f for index, f in enumerate(asked) if index in looked.solved and f.title.casefold() not in again]
    unsolved = [finding for finding in asked if finding not in solved]
    known = {finding.title.casefold() for finding in unsolved}
    fresh = [finding for finding in looked.findings if finding.title.casefold() not in known]
    return replace(
        ours,
        checker=looked.checker,
        open=[*fresh, *_not_said_yet(list(ours.open), fresh)],
        stayed=[*unsolved, *ours.stayed],
        fixed=[*solved, *ours.fixed],
        offer=looked.offer,
    )


def _not_said_yet(mine: list[Finding], theirs: Sequence[Finding]) -> list[Finding]:
    """BotDesk's own findings, without the ones the checker already lists (it was shown them)."""
    said = " ".join(f"{finding.problem} {finding.evidence}" for finding in theirs)
    return [finding for finding in mine if finding.key.removeprefix("numbers ") not in said]


async def _tell(state: RunState, deps: RunDeps, now: str, checker: CheckerChoice | None = None) -> None:
    """The chat shows "Checking the work…" under the answer. While it's being fixed, what comes next takes
    the answer's place."""
    if message_id := state.get("reply_message_id"):
        data = {"messageId": message_id, "botId": str(deps.bot_id), "state": now}
        await deps.reporter.send("reply_check", {**data, "checker": checker.as_json() if checker else None})
