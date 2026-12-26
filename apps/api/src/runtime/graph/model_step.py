"""One model step (`call_model`): the step and time limits (and the last answer at them), free steps, the
reminder after an empty answer, and messages sent with Send now joining the conversation."""

import logging
import time
import uuid
from dataclasses import replace
from datetime import datetime

from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    message_to_dict,
    messages_from_dict,
)
from langgraph.runtime import Runtime

from src.core.database import utcnow
from src.plugins.follow_ups import SET_FOLLOW_UP
from src.plugins.team import HANDOFF_TOOL
from src.runtime import tool_search
from src.runtime.call_ids import with_own_ids
from src.runtime.chat_model import ModelPrice
from src.runtime.compaction import compact
from src.runtime.graph.context import (
    FROM_PERSON,
    _a_person_asked,
    _history_lines,
    _models_now,
    _or_default,
    _skill_cards,
    _task_brief,
    _taught,
    _teammates,
    _toolset,
    _trigger_text,
)
from src.runtime.graph.correcting import is_correcting
from src.runtime.graph.deps import RunDeps
from src.runtime.graph.errors import LimitReached, ModelCallFailed, RunError, RunStopped
from src.runtime.graph.limit_stop import STILL_CALLING_NOTE, WRAP_UP_NOTE
from src.runtime.graph.model_call import ModelCall, _check_budget, ask_model
from src.runtime.graph.pictures import PICTURE_CHARS, pictures_for
from src.runtime.graph.rounds import may_go_on
from src.runtime.graph.state import RunState
from src.runtime.graph.tool_offer import _matching_names, _more_tools, _offered
from src.runtime.lesson_tool import TELL_LESSON
from src.runtime.limits import limit_reached
from src.runtime.plans import UPDATE_PLAN
from src.runtime.prompt import (
    CLOCK_STEP,
    COMPUTER_RUN_TOOL,
    build_prompt,
    later_text,
    new_message_text,
    now_text,
)
from src.runtime.read_result import READ_RESULT
from src.runtime.skills import READ_SKILL
from src.services import (
    run_event_service,
    run_service,
)

logger = logging.getLogger(__name__)


STEP_SEPARATOR = "\n\n"  # between the text of two model steps in one reply

# Steps that only plan or look something up (their calls are all among these) don't use the run's step
# limit, up to FREE_STEPS of them per run: a bot that keeps its plan up to date gets as many working
# steps as one that doesn't, and one that only plans still stops. `steps_used` still counts every step.
FREE_TOOLS = frozenset({UPDATE_PLAN, tool_search.FIND_TOOLS, READ_SKILL, READ_RESULT, TELL_LESSON})

FREE_STEPS = 10

ANSWER_REMINDER = (
    "[BotDesk] You haven't written an answer yet. Write it now for the people in this chat, from what "
    "you've found so far."
)


async def call_model(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    deps = runtime.context
    async with deps.sessionmaker() as db:
        step = await run_service.start_step(db, deps.run_id)
    if step.stop_requested:
        raise RunStopped
    elapsed = time.monotonic() - deps.started_at
    # The row's limit has grown by the free steps given since this stretch of the run started; the
    # message still names the limit it started with.
    given = step.max_steps - deps.limits.max_steps
    # Its answer is written, and a check sent it back: this one call may change its words, nothing else. It
    # has no limit to stop at: out of time or out of budget, the first answer is saved (`answer_to_keep`).
    correcting = is_correcting(state)
    at_limit = (
        None if correcting else limit_reached(deps.limits, steps_used=step.steps_used - given, elapsed_seconds=elapsed)
    )

    # The bot as it is now: an edit made while it works (name, instructions, models) applies from this step.
    async with deps.sessionmaker() as db:
        now = await run_service.bot_now(db, deps.run_id)
    if now is None:
        raise RunError("This bot was removed while it worked.")
    tools_of_run = await _toolset(deps)
    model_id, backup = await _or_default(deps, *_models_now(state, now), local_agents="none")
    price = await deps.price_for(model_id)
    if "app_tokens_limit" not in state:
        state = {**state, "app_tokens_limit": tool_search.app_tokens_limit(price.context_window)}
    found = state.get("found_tools")
    if found is None:  # the run's first call: the tools that match the message that started it
        found = _matching_names(state, tools_of_run, _trigger_text(state), found=[], limit=tool_search.PRESELECTED)
    offered = _offered(state, tools_of_run, found)
    today, told_time_at, later = _clock(state, utcnow(), tell=not correcting)
    prompt = build_prompt(
        bot_name=now.name,
        instructions=now.instructions,
        memories=state.get("memories", []),
        history=_history_lines(state),
        group=state.get("group", False),
        guest=state.get("guest", False),
        asked_by_bot=state.get("hop", 0) > 0,
        can_hand_off=tools_of_run.get(HANDOFF_TOOL) is not None,
        has_computer=tools_of_run.get(COMPUTER_RUN_TOOL) is not None,
        can_follow_up=tools_of_run.get(SET_FOLLOW_UP) is not None,
        teammates=_teammates(state),
        more_teammates=state.get("more_teammates", 0),
        task=_task_brief(state),
        summary=state.get("summary"),
        more_tools=_more_tools(tools_of_run) if offered.on_demand else None,
        skills=_skill_cards(state),
        taught=_taught(state),
        today=today,
    )
    # From here on the run only adds to what it sent before (`runtime/prompt.py`).
    turns = [*state.get("turns", []), *(message_to_dict(HumanMessage(content=text)) for text in later)]
    prompt_chars = sum(len(str(message.content)) for message in [*prompt, *messages_from_dict(turns)])
    remaining_usd = await _check_budget(deps, price, prompt_chars)
    if at_limit and (number := await may_go_on(deps, state)):
        return {"next_round": number}
    # The reply's id is chosen at the first step, so every streamed piece and the saved message share it.
    message_id = state.get("reply_message_id") or str(uuid.uuid4())
    earlier = state.get("reply", "")
    # Messages sent with "send now" join only now, after the checks that could end the run. A run at its
    # limit, or one that only corrects its words, leaves them: their own runs answer them, with tools.
    taken_before = state.get("taken_message_ids", [])
    news = await _take_new_messages(deps, already=taken_before) if not (at_limit or correcting) else {}
    turns = [*turns, *(message_to_dict(_from_person(text)) for text in news.values())]
    if at_limit:
        turns = [*turns, message_to_dict(HumanMessage(content=WRAP_UP_NOTE.format(reason=at_limit)))]
    # Older tool results are cut short once a run has read a lot (compaction): the state keeps them whole.
    messages = compact([*prompt, *messages_from_dict(turns)], reads_again=True)
    pictures, tainted = await pictures_for(
        deps, messages, models=(model_id, backup), tainted=state.get("tainted", False)
    )
    call = ModelCall(
        messages=messages,
        pictures=pictures,
        tools=offered.tools,
        with_find_tools=offered.on_demand,
        with_read_skill=bool(state.get("skills")),
        with_read_result=True,
        with_lesson=_a_person_asked(state),
        message_id=message_id,
        separator=STEP_SEPARATOR if earlier else "",
        remaining_usd=remaining_usd,
        prompt_chars=sum(len(str(message.content)) for message in messages) + PICTURE_CHARS * len(pictures),
        only_words=correcting,
    )
    try:
        if at_limit:
            answer, model_id, backup = await _last_answer(deps, call, model_id, backup, price, reason=at_limit)
        else:
            answer, model_id, backup = await _ask(deps, call, model_id, backup, price)
    except Exception:
        # The model never read them: their own runs answer them (not on Stop, which cancels instead).
        await _give_back(deps, list(news))
        raise
    if correcting and answer.tool_calls:
        # It wants to act again. The call is never made, and words around it aren't an answer: the first stands.
        logger.info("Run %s: a tool call in a corrected answer was dropped", deps.run_id)
        answer = AIMessage(content="")
    answer = with_own_ids(answer, messages)
    text = answer.text
    calls = [{"id": call["id"], "name": call["name"], "args": call["args"]} for call in answer.tool_calls]
    free_steps = state.get("free_steps", 0)
    only_planning = bool(calls) and free_steps < FREE_STEPS and all(call["name"] in FREE_TOOLS for call in calls)
    # Some models stop without a word (often right after a tool's answer): remind them once, in the
    # run's turns only (never saved to the chat), rather than post an empty reply. The empty answer
    # itself isn't kept: some providers refuse an empty assistant message.
    answer_again = not calls and not text.strip() and not state.get("reminded", False) and not correcting
    if answer_again:
        turns = [*turns, message_to_dict(HumanMessage(content=ANSWER_REMINDER))]
    if only_planning or answer_again:  # the quiet step is free too, so a bot quiet on its last step still answers
        free_steps += 1
        async with deps.sessionmaker() as db:
            await run_service.give_free_step(db, deps.run_id)
    return {
        "tainted": tainted,
        "free_steps": free_steps,
        "answer_again": answer_again,
        "reminded": state.get("reminded", False) or answer_again,
        "reply": earlier + STEP_SEPARATOR + text if earlier and text else earlier or text,
        "reply_message_id": message_id,
        "turns": [*turns, message_to_dict(answer)] if calls or at_limit else turns,
        "limit_stop": at_limit,
        "pending_calls": calls,
        "taken_message_ids": [*taken_before, *(str(message_id) for message_id in news)],
        "found_tools": found,
        "app_tokens_limit": state["app_tokens_limit"],
        "today": today,
        "told_time_at": told_time_at.isoformat(),
        "model_id": model_id,
        "backup_model_id": backup,
        "configured_models": [now.model_id, now.backup_model_id],
        "bot_name": now.name,
        "instructions": now.instructions,
        "security_level": now.security_level,
        "own_security_level": now.own_security_level,
    }


def _clock(state: RunState, now: datetime, *, tell: bool) -> tuple[str, datetime, list[str]]:
    """What the prompt says the time is (as it said at the run's first step), when the run was last told the
    time, and the note that tells it again, when that was a while ago (and it may `tell`)."""
    zone, today, told_at = state.get("timezone"), state.get("today"), state.get("told_time_at")
    if today is None or told_at is None:
        return now_text(now, zone), now, []
    if not tell or now - datetime.fromisoformat(told_at) < CLOCK_STEP:
        return today, datetime.fromisoformat(told_at), []
    return today, now, [later_text(now, zone)]


async def _ask(
    deps: RunDeps, call: ModelCall, model_id: str, backup: str, price: ModelPrice
) -> tuple[AIMessage, str, str]:
    """The model's answer, or the backup model's when its provider can't serve us now and nothing reached
    the chat; the backup then serves the rest of the run (each step would otherwise wait out the provider's
    retries). Returns the answer, and the model and backup from now on."""
    try:
        return await ask_model(deps, call, model_id, price), model_id, backup
    except ModelCallFailed as failed:
        if not (failed.backup_may_answer and backup and backup != model_id):
            raise
        logger.warning("Run %s: %s failed (%s); the backup model %s answers", deps.run_id, model_id, failed, backup)
    price = await deps.price_for(backup)
    # Its own budget check: the backup may cost more. BudgetReached gives the messages back (`call_model`).
    call = replace(call, remaining_usd=await _check_budget(deps, price, call.prompt_chars))
    return await ask_model(deps, call, backup, price), backup, ""


async def _last_answer(
    deps: RunDeps, call: ModelCall, model_id: str, backup: str, price: ModelPrice, *, reason: str
) -> tuple[AIMessage, str, str]:
    """At its limit: an answer in words from what the run has. The tools stay in the request (taking them out
    would send the whole prompt past the provider's cache), but no call is carried out: a model that calls one
    anyway is told so and asked once more. No words at all, or no model to ask: the run stops as failed."""
    said: list[str] = []
    try:
        for _ in range(2):
            answer, model_id, backup = await _ask(deps, call, model_id, backup, price)
            if answer.text.strip():
                said.append(answer.text)
            if said and not answer.tool_calls:
                break
            price = await deps.price_for(model_id)
            call = replace(
                call,
                messages=[*call.messages, HumanMessage(content=STILL_CALLING_NOTE)],
                separator=STEP_SEPARATOR if said else call.separator,
                remaining_usd=await _check_budget(deps, price, call.prompt_chars),
            )
    except ModelCallFailed as failed:
        if not said:
            raise LimitReached(reason) from failed
    if not said:
        raise LimitReached(reason)
    return AIMessage(content=STEP_SEPARATOR.join(said)), model_id, backup


def _from_person(text: str) -> HumanMessage:
    """Marked as a person's own words (never sent to the model): the addresses in it are given (ADR 0037)."""
    return HumanMessage(content=text, additional_kwargs={FROM_PERSON: True})


async def _take_new_messages(deps: RunDeps, *, already: list[str]) -> dict[uuid.UUID, str]:
    """Messages sent with "send now" while this run works (ADR 0022), as {message id: the text the
    model reads}, oldest first. Ones taken just now have their own queued runs reported finished
    (the chat stops showing them as waiting) and are reported read; ones taken before a restart
    come back without new events."""
    async with deps.sessionmaker() as db:
        taken = await run_service.take_new_messages(db, deps.run_id, already=set(already))
        if not taken:
            return {}
        for new in taken:
            if not new.fresh:
                continue
            run_event_service.add_event(
                db,
                org_id=deps.org_id,
                thread_id=deps.thread_id,
                run_id=new.run_id,
                kind="run_finished",
                data={"status": "cancelled"},
            )
            deps.reporter.add(db, "message_read", {"messageId": str(new.message_id)})
        await db.commit()
    deps.reporter.announce()
    return {new.message_id: new_message_text(new.line.author, new.line.text) for new in taken}


async def _give_back(deps: RunDeps, message_ids: list[uuid.UUID]) -> None:
    """The step that took these messages failed: queue their own runs again, so each is answered.
    Saved first, then the jobs in a transaction of their own: a run that still has its old job
    waiting refuses a second one, and that refusal mustn't undo the runs being queued again (a run
    left without a job is picked up by the recovery pass anyway)."""
    if not message_ids:
        return
    async with deps.sessionmaker() as db:
        runs = await run_service.give_back(db, deps.run_id, message_ids)
        await db.commit()
    if runs:
        async with deps.sessionmaker() as db:
            await deps.start_runs(db, runs)
            await db.commit()
