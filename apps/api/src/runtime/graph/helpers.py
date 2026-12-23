"""Helpers at work (ADR 0047): `web.helpers` sends out up to four, side by side.

    start_helpers ⇉ helper (one step of the graph each) ⇉ helpers_done → finish_call

Each `helper` is a small loop of its own (ask the model, look things up, report) in a clean context. Its model
calls go through `ask_model` and its lookups through the tool pipeline, so its cost, the bot's budget, the
policy and the records are the run's own. LangGraph saves each helper's finding as it ends: after a restart
only the unfinished ones start again. Whatever goes wrong in one costs only its own part; Stop cancels the
run's task, and all of them with it."""

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from functools import partial
from typing import Any, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolCall, ToolMessage
from langgraph.runtime import Runtime
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.database import is_in_memory, utcnow
from src.model_providers.prompt_cache import cache_point
from src.model_providers.smaller import smaller_model
from src.plugins.core import CORE_PLUGIN_IDS
from src.plugins.registry import RegisteredTool
from src.plugins.web import WEB_HELPERS, WEB_READ, HelpersArgs
from src.runtime import tool_pipeline, tool_search
from src.runtime.chat_model import ModelPrice, passes_by_itself
from src.runtime.compaction import compact
from src.runtime.graph.context import _level_now, _openings, _toolset
from src.runtime.graph.deps import RunDeps
from src.runtime.graph.errors import ModelCallFailed, RunError
from src.runtime.graph.model_call import ModelCall, _check_budget, ask_model
from src.runtime.graph.state import RunState
from src.runtime.graph.tool_calls import _execute_deps, refuse_while_correcting
from src.runtime.graph.tool_offer import app_tokens, names_that_fit
from src.runtime.helper_card import HELPERS_UPDATED, LiveHelper
from src.runtime.helpers import (
    CALLS_AT_ONCE,
    HELPER_SECONDS,
    HELPER_STEPS,
    NEEDS_A_PERSON,
    ONE_AT_A_TIME,
    REPORT_NOW,
    REPORT_SHARE,
    Finding,
    HelperJob,
    for_helpers,
    given_in,
    helper_addresses,
    report_of,
    result_of,
    shares,
    system_text,
    why_not,
)
from src.runtime.limits import wrap_up_seconds
from src.runtime.prompt import now_text
from src.runtime.reporter import RunReporter
from src.runtime.tool_pipeline import ExecuteDeps, Openings, ToolCallRequest, ToolOutcome
from src.runtime.toolset import Toolset
from src.services import tool_execution_service as executions

logger = logging.getLogger(__name__)

A_MOMENT = 2.0  # seconds before a model with a brief trouble is asked again; its SDK has already waited too

NO_REPORT = "It stopped without a report."
TOOK_TOO_LONG = "It ran out of time."
WENT_WRONG = "Something went wrong while it was reading."
STARTED_AGAIN = "BotDesk restarted while this was going on."
NOT_IN_TIME = "Not finished: the time for reading was up."


async def start_helpers(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """Work out each helper's job. Nothing is read here. Too many, or too late: the bot is told why."""
    deps = runtime.context
    call = state["call"]
    if refused := await refuse_while_correcting(state, deps):
        return {"call": refused, "helper_jobs": []}
    execution_id = uuid.UUID(call["executionId"])
    used = state.get("helpers_used", 0)
    async with deps.sessionmaker() as db:
        row = await executions.get(db, execution_id)
        if row is None:
            raise RuntimeError(f"Tool execution {execution_id} is missing")
        briefs = HelpersArgs.model_validate(row.args).helpers
        refusal = row.error or why_not(len(briefs), used=used, seconds_left=_seconds_left(deps))
        if refusal:
            await executions.settle(db, execution_id, error=refusal)
            await db.commit()
            return {"call": {**call, "result": f"Not done: {refusal}", "failed": True}, "helper_jobs": []}
    openings = _openings(state, deps)
    jobs: list[HelperJob] = []
    for n, (brief, share) in enumerate(zip(briefs, shares(openings.left, len(briefs)), strict=True)):
        given, from_people = given_in(brief.task, openings.given)
        jobs.append(
            HelperJob(
                n=n,
                execution_id=str(execution_id),
                message_id=state["reply_message_id"],
                looking_for=" ".join(brief.looking_for.split()),
                task=brief.task,
                bot_name=state["bot_name"],
                model_id=state["model_id"],
                timezone=state.get("timezone"),
                tainted=state.get("tainted", False),
                given=given,
                from_people=from_people,
                openings=share,
                app_tokens=app_tokens(state),
            )
        )
    await deps.reporter.send(HELPERS_UPDATED, _event(deps, jobs[0], [_live(job) for job in jobs]))
    return {"helper_jobs": jobs, "helpers_used": used + len(jobs)}


async def helper(state: HelperJob, runtime: Runtime[RunDeps]) -> RunState:
    """One helper, from its task (all it's given of the run) to its finding. It never fails the run: what went
    wrong is its finding."""
    return {"findings": {str(state["n"]): await _Helper(_one_at_a_time(runtime.context), state).work()}}


async def helpers_done(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """All of them have ended: their findings are the call's result, and outside text like a page's."""
    deps = runtime.context
    call = state["call"]
    findings = sorted(state.get("findings", {}).values(), key=lambda finding: finding["n"])
    result = result_of(findings)
    async with deps.sessionmaker() as db:
        await executions.settle(db, uuid.UUID(call["executionId"]), result=result)
        await executions.mark_run_tainted(db, deps.run_id)
        await db.commit()
    return {
        "call": {
            **call,
            "result": tool_pipeline.success(WEB_HELPERS, result, untrusted=True).text,
            "failed": all(finding["status"] == "failed" for finding in findings),
        },
        "tainted": True,
        "given_opened": state.get("given_opened", 0) + sum(finding["opened"] for finding in findings),
        "helper_jobs": [],
        "findings": {},
    }


def _seconds_left(deps: RunDeps) -> float:
    """Of the run's time, less what it keeps for its own answer."""
    seconds = deps.limits.max_seconds
    return seconds - wrap_up_seconds(seconds) - (time.monotonic() - deps.started_at)


def _live(job: HelperJob) -> LiveHelper:
    return LiveHelper(job["n"], job["looking_for"])


def _event(deps: RunDeps, job: HelperJob, changed: list[LiveHelper]) -> dict[str, Any]:
    return {
        "messageId": job["message_id"],
        "botId": str(deps.bot_id),
        "id": job["execution_id"],
        "helpers": [live.shown() for live in changed],
    }


@dataclass(frozen=True)
class _LiveReporter(RunReporter):
    """Reports a helper's lookups as what that helper is doing, rather than as tool lines of the bot's own."""

    deps: RunDeps
    job: HelperJob
    live: LiveHelper

    def add(self, db: AsyncSession, kind: str, data: dict[str, Any]) -> None:
        if kind == "tool_started":
            self.live.now = {"tool": data["tool"], "args": executions.telling_args(data["args"])}
        elif kind == "tool_finished" and not self._read_a_page(data):
            return  # nothing new to show: the next lookup, or its report, replaces what it was doing
        super().add(db, HELPERS_UPDATED, _event(self.deps, self.job, [self.live]))

    def _read_a_page(self, finished: dict[str, Any]) -> bool:
        page = finished.get("result") or {}
        if finished["tool"] != WEB_READ or finished["status"] != "succeeded" or not page.get("url"):
            return False
        return self.live.read(str(page.get("title") or ""), str(page["url"]))


class _Helper:
    def __init__(self, deps: RunDeps, job: HelperJob) -> None:
        self.job = job
        self.live = _live(job)
        said = deps.reporter
        self.deps = replace(
            deps,
            reporter=_LiveReporter(
                said.sessionmaker, said.bus, said.org_id, said.thread_id, said.run_id, deps, job, self.live
            ),
        )
        self.given = helper_addresses(job)
        self.opened = 0
        self.tainted = job["tainted"]
        # The small one first; the bot's own (about ten times the price) when that one can't answer.
        self.models = [model for model in (smaller_model(job["model_id"]), job["model_id"]) if model]
        self.seconds = max(1.0, min(HELPER_SECONDS, _seconds_left(deps)))
        self.report_at = time.monotonic() + self.seconds * (1 - REPORT_SHARE)
        self.out_of_time = False  # its reading was cut short, so what's left is its report

    async def work(self) -> Finding:
        await self._close_unfinished(STARTED_AGAIN)  # it's running again after a restart
        found = ""
        try:
            async with asyncio.timeout(self.seconds):
                found = report_of(await self._read_and_report(), self.given)
            self.live.status = "done"
        except TimeoutError:
            await self._failed(TOOK_TOO_LONG)
        except RunError as error:  # no model could answer, or the budget is used up
            await self._failed(str(error))
        except Exception:
            logger.exception("A helper of run %s failed", self.deps.run_id)
            await self._failed(WENT_WRONG)
        self.live.now = None
        await self.deps.reporter.send(HELPERS_UPDATED, {})  # as it is now (`_LiveReporter`)
        return Finding(
            n=self.job["n"],
            looking_for=self.job["looking_for"],
            status=self.live.status,
            found=found,
            why=self.live.why,
            pages=self.live.pages,
            opened=self.opened,
        )

    async def _failed(self, why: str) -> None:
        self.live.status, self.live.why = "failed", why
        await self._close_unfinished(why)

    async def _close_unfinished(self, why: str) -> None:
        """A lookup cut off in the middle is over: left as it was, it would look as if it might still happen."""
        async with self.deps.sessionmaker() as db:
            await executions.close_helper_calls(db, self.deps.run_id, id_starts=self._id_starts, error=why)
            await db.commit()

    @property
    def _id_starts(self) -> str:
        return f"helper-{self.job['execution_id']}-{self.job['n']}-"

    async def _read_and_report(self) -> str:
        today = now_text(utcnow(), self.job["timezone"])
        messages: list[BaseMessage] = [
            cache_point(SystemMessage(content=system_text(self.job, today))),  # each step sends it all again
            HumanMessage(content=self.job["task"]),
        ]
        went_quiet = False
        for step in range(1, HELPER_STEPS + 1):
            last = went_quiet or self.out_of_time or step == HELPER_STEPS or time.monotonic() > self.report_at
            if last:
                messages.append(HumanMessage(content=REPORT_NOW))
            tools = for_helpers(await _toolset(self.deps))
            answer = await self._ask(messages, self._offered(tools).tools, only_words=last)
            if answer.text.strip() and (last or not answer.tool_calls):
                return answer.text
            if last:
                break
            went_quiet = not answer.tool_calls  # it stopped without a word: asked once more, for its report
            if answer.tool_calls:
                messages += [answer, *await self._look_up(answer.tool_calls)]
        raise RunError(NO_REPORT)

    def _offered(self, tools: Toolset) -> tool_search.OfferedTools:
        """All it may use of a small set; of a bot with very many tools, the core ones and what fits its task."""
        limit = self.job["app_tokens"]
        offer = partial(
            tool_search.tools_for_call, tools.tools(), core_plugins=CORE_PLUGIN_IDS, most_used=[], limit=limit
        )
        task = self.job["task"]
        return offer(
            found=names_that_fit(offer(found=[]), tools, task, limit=tool_search.PRESELECTED, app_tokens=limit)
        )

    async def _ask(self, messages: list[BaseMessage], tools: list[RegisteredTool], *, only_words: bool) -> AIMessage:
        tried_again = False
        while True:
            model_id = self.models[0]
            price = await self.deps.price_for(model_id)
            lighter = compact(messages)
            chars = sum(len(str(message.content)) for message in lighter)
            call = ModelCall(
                messages=lighter,
                tools=tools,
                with_find_tools=False,
                with_read_skill=False,
                with_plan=False,
                only_words=only_words,  # its report: no tool to call instead
                message_id=None,
                separator="",
                remaining_usd=await _check_budget(self.deps, price, chars),
                prompt_chars=chars,
            )
            try:
                return await ask_model(self.deps, call, model_id, price)
            except ModelCallFailed as failed:
                if passes_by_itself(failed) and not tried_again:
                    logger.info("Run %s: a helper's %s failed (%s); trying again", self.deps.run_id, model_id, failed)
                    tried_again = True
                    await asyncio.sleep(A_MOMENT)
                    continue
                if len(self.models) == 1:
                    raise
                logger.info(
                    "Run %s: a helper's %s failed (%s); using the bot's own", self.deps.run_id, model_id, failed
                )
                self.models = self.models[1:]

    async def _look_up(self, calls: list[ToolCall]) -> list[ToolMessage]:
        """Its calls through the pipeline, together: decided as the bot's own are, for a run that has read what
        this helper has. What would need a person is refused, since nobody is there to ask."""
        deps = self.deps
        tools = for_helpers(await _toolset(deps))  # as they are now: one may have been switched off while it thought
        answers: dict[int, str] = {}
        ready: list[tuple[int, uuid.UUID]] = []
        async with deps.sessionmaker() as db:
            level, capped = await _level_now({}, deps, db)
            for i, call in enumerate(calls):
                if len(ready) == CALLS_AT_ONCE:
                    answers[i] = ONE_AT_A_TIME
                    continue
                request = ToolCallRequest(
                    id=f"{self._id_starts}{uuid.uuid4().hex}", name=call["name"], args=call["args"]
                )
                prepared = tool_pipeline.prepare(
                    tools,
                    request,
                    level=level,
                    tainted=self.tainted,
                    connections=tools.connections,
                    capped_by_ceiling=capped,
                    has_read=deps.has_read,
                    openings=Openings(self.given, left=self.job["openings"] - self.opened) if self.tainted else None,
                )
                if prepared.decision != "auto":
                    answers[i] = prepared.refusal or NEEDS_A_PERSON
                    continue
                recorded = await tool_pipeline.record(
                    db,
                    deps.run_ref,
                    prepared,
                    tainted=self.tainted,
                    approval_expiry=deps.approval_expiry,
                    helper_of=uuid.UUID(self.job["execution_id"]),
                )
                self.opened += prepared.given_opened
                ready.append((i, recorded.execution.id))
            await db.commit()
        for call in calls:
            self.given.asked_by_the_bot(call["args"])
        run_deps = _execute_deps(deps, tools)
        outcomes = await asyncio.gather(
            *(self._in_time(run_deps, execution_id) for _, execution_id in ready), return_exceptions=True
        )
        if self.out_of_time:
            await self._close_unfinished(NOT_IN_TIME)
        for (i, _), outcome in zip(ready, outcomes, strict=True):  # all have ended before one's error ends the helper
            if isinstance(outcome, BaseException):
                raise outcome
            answers[i] = outcome.text
            self.tainted = self.tainted or outcome.tainted
            tool = tools.get(calls[i]["name"])
            if tool is not None and tool.spec.gives_addresses:
                self.given.in_a_result(outcome.text)
        return [
            ToolMessage(content=answers[i], tool_call_id=call["id"] or "", name=call["name"])
            for i, call in enumerate(calls)
        ]

    async def _in_time(self, run_deps: ExecuteDeps, execution_id: uuid.UUID) -> ToolOutcome:
        """One lookup, for as long as there's time to read: a slow page mustn't cost the helper its report."""
        try:
            async with asyncio.timeout(self.report_at - time.monotonic()):
                return await tool_pipeline.execute(run_deps, execution_id)
        except TimeoutError:
            self.out_of_time = True
            return ToolOutcome(text=NOT_IN_TIME, tainted=False, failed=True)


def _one_at_a_time(deps: RunDeps) -> RunDeps:
    """SQLite in memory (tests, a quick look without a database) has one connection for everyone, and a session
    that closes undoes what another was still saving: there, helpers use the database in turn. Elsewhere every
    session has a connection of its own, and nothing changes."""
    if not is_in_memory(deps.settings.sqlalchemy_url):
        return deps

    @asynccontextmanager
    async def session() -> AsyncIterator[AsyncSession]:
        async with deps.one_connection, deps.sessionmaker() as db:
            yield db

    async def model_for(model_id: str) -> BaseChatModel:
        async with deps.one_connection:
            return await deps.model_for(model_id)

    async def price_for(model_id: str) -> ModelPrice:
        async with deps.one_connection:
            return await deps.price_for(model_id)

    in_turn = cast("async_sessionmaker[AsyncSession]", session)
    reporter = replace(deps.reporter, sessionmaker=in_turn)
    return replace(deps, sessionmaker=in_turn, reporter=reporter, model_for=model_for, price_for=price_for)
