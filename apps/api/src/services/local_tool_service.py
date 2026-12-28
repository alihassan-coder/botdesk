"""BotDesk's tools in a local turn (ADR 0036, docs/architecture/local-agents-tools-contract.md): the tools a
local agent is offered (`offer`), and its calls to them (`call`).

A call goes through the same pipeline as any bot's (`runtime.tool_pipeline`: validated, decided by the policy
at the run's level and taint now, approved by a person where it must be, run at most once), but in the API
process, while the run itself waits for the desktop. The desktop app asks for a call again and again with the
same `callId` until it's `done`: whoever asks first after it may run, runs it, in that request.

Each ask holds the run's and the turn's locks for one short transaction, where it's checked that the turn is
still being worked on, and where the call is claimed: so a call never starts after its turn ended, and two
asks never both run it. The tool then runs with no transaction open.

An agent that goes on after it was stopped (ADR 0040) may make a call it made before: it's answered from the
record the first time, not made again (`_made_before`). A call approved while no agent was there to ask for it is
made here all the same (`settle`), and the agent hears what came of it.
"""

import hashlib
import uuid
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal, cast

from botdesk_plugin_sdk import RiskClass
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import Settings
from src.core.database import as_utc, utcnow
from src.models import LocalTurn, Run, ToolExecution
from src.models.bot import SecurityLevel
from src.plugins.browser import BROWSER_PLUGIN_ID
from src.plugins.core import CORE_PLUGIN_IDS
from src.plugins.files import FILES_FETCH, FILES_SEND, carrying
from src.plugins.registry import ToolRegistry
from src.plugins.team import HANDOFF_TOOL, HandoffArgs, is_team_tool
from src.plugins.web import WEB_HELPERS
from src.runtime import lesson_tool, local_tools, read_result, tool_pipeline, tool_search, toolset
from src.runtime.event_bus import EventBus
from src.runtime.graph.handoffs import handoff_result
from src.runtime.policy import looser_than
from src.runtime.prompt import results_text
from src.runtime.reporter import RunReporter
from src.runtime.skills import READ_SKILL, not_found_text, read_text
from src.runtime.tool_access import ToolAccessProvider
from src.runtime.tool_pipeline import (
    ExecuteDeps,
    NeedsAttention,
    PreparedCall,
    StartedCall,
    ToolCallRequest,
    finished_event,
)
from src.runtime.tool_search import FIND_TOOLS
from src.schemas.desktop import FileFetchIn, ToolCallAnswer, ToolCallIn, TurnToolsOut
from src.services import (
    approval_service,
    local_turn_record,
    local_turn_service,
    local_turn_waits,
    run_service,
    skill_service,
    storage_service,
    task_service,
    tool_execution_service,
)
from src.services import local_turn_core as core
from src.services.mcp_server_service import McpRuntime
from src.services.push_notices import Tell
from src.services.tool_execution_service import Recorded, RunRef

if TYPE_CHECKING:
    from src.runtime.runner import RunManager

MADE_BEFORE = (
    "You made this same call before you were stopped, so it wasn't made again. Below is what came of it. If you "
    "really mean it a second time, make the call once more."
)
# How long past its tool's time limit a call may stay `started` before nobody can still be running it.
GRACE_SECONDS = 15


@dataclass(frozen=True)
class ToolDeps:
    """What running tools takes. Every process has it, the API with a separate worker too."""

    sessionmaker: async_sessionmaker[AsyncSession]
    bus: EventBus
    settings: Settings
    registry: ToolRegistry
    mcp: McpRuntime
    access: ToolAccessProvider
    # Defer a new run's job, in the caller's transaction (a handed-off task's child run).
    start_runs: Callable[[AsyncSession, list[Run]], Awaitable[None]]
    # Stop a run whose requester left its chat, with its own transaction (`RunManager.stop_as_left`).
    stop_as_left: Callable[[uuid.UUID], Awaitable[None]]
    # Say on people's phones that an approval waits, in the caller's transaction (`RunManager.tell`).
    tell: Tell


def tool_deps(runs: "RunManager") -> ToolDeps:
    return ToolDeps(
        sessionmaker=runs.sessionmaker,
        bus=runs.bus,
        settings=runs.settings,
        registry=runs.registry,
        mcp=runs.mcp,
        access=runs.tool_access,
        start_runs=runs.start,
        stop_as_left=runs.stop_as_left,
        tell=runs.tell,
    )


async def offer(deps: ToolDeps, desktop_id: uuid.UUID, turn_id: uuid.UUID) -> TurnToolsOut:
    """The tools the turn's agent may use now, and what it's told about them."""
    async with deps.sessionmaker() as db:
        # The app starts the agent after this: once it did, an agent that's gone may have done something.
        turn, run = await local_turn_service.working_turn(db, desktop_id, turn_id)
        turn.last_event_at = utcnow()
        await db.commit()
        tools = await _toolset(deps, db, run)
        since = utcnow() - tool_search.MOST_USED_WINDOW
        most_used = await tool_execution_service.most_used(
            db, run.bot_id, since=since, limit=tool_search.MOST_USED, exclude_plugins=CORE_PLUGIN_IDS
        )
        skills = await skill_service.cards_of_bot(db, run.bot_id)
        teammates, more = await run_service.teammates_of(db, org_id=run.org_id, bot_id=run.bot_id)
        with_files = await _toolset(deps, db, run, moves_files=True)
        max_bytes = await storage_service.largest_file(db, run.org_id, deps.settings)
        browser = await local_turn_service.why_no_browser(db, desktop_id, run.bot_id, deps.settings) is None
    out = local_tools.turn_tools(tools, most_used=most_used, skills=skills, teammates=teammates, more_teammates=more)
    out.file_tools = local_tools.file_tools(with_files, max_bytes)
    out.browser_holds = browser
    return out


async def send_file(
    deps: ToolDeps, desktop_id: uuid.UUID, turn_id: uuid.UUID, *, call_id: str, path: str, data: bytes
) -> ToolCallAnswer:
    """The agent sends a file from its computer (`files.send`, ADR 0057): a call like any other, with the bytes
    next to it. The app may ask again with the same `call_id`: with other bytes, when the agent changed the
    file meanwhile, it's another call."""
    sha256 = hashlib.sha256(data).hexdigest()
    arguments = {"path": path, "sha256": sha256}
    body = ToolCallIn(call_id=f"{call_id}-{sha256[:16]}", name=FILES_SEND, arguments=arguments)
    with carrying(data):
        return await call(deps, desktop_id, turn_id, body, moves_files=True)


async def fetch_file(
    deps: ToolDeps, desktop_id: uuid.UUID, turn_id: uuid.UUID, body: FileFetchIn
) -> bytes | ToolCallAnswer:
    """A file of BotDesk's for the agent's computer (`files.fetch`), or why it doesn't get it. Each ask is a call
    of its own, as it only reads."""
    asked = ToolCallIn(call_id=f"fetch_{uuid.uuid4().hex}", name=FILES_FETCH, arguments=body.model_dump())
    with carrying() as carried:
        answer = await call(deps, desktop_id, turn_id, asked, moves_files=True)
    return answer if answer.is_error or carried.data is None else carried.data


async def call(
    deps: ToolDeps, desktop_id: uuid.UUID, turn_id: uuid.UUID, body: ToolCallIn, *, moves_files: bool = False
) -> ToolCallAnswer:
    """Make this call, or see how it's going: `pending` while it waits for a person or still runs. When it
    may run now, it runs here, for as long as its tool takes. `moves_files`: it comes with a file, or for one."""
    async with deps.sessionmaker() as db:
        turn, run = await local_turn_service.working_turn(db, desktop_id, turn_id)
        reporter = RunReporter(deps.sessionmaker, deps.bus, run.org_id, run.thread_id, run.id)
        asked = _Asked(deps, db, turn, run, reporter, moves_files)
        step = await asked.next_step(body)
        await db.commit()
    asked.reporter.announce()
    if isinstance(step, ToolCallAnswer):
        return step
    try:
        outcome = await tool_pipeline.run_started(step.deps, step.call)
    except NeedsAttention as unknown:  # it may have been done: its agent checks, instead of a person
        return _done(str(unknown), failed=True)
    return _done(outcome.text, failed=outcome.failed)


async def settle(deps: ToolDeps, turn_id: uuid.UUID) -> None:
    """Something was decided, or done, that a turn without an agent waits for (ADR 0040): its approved calls are
    made now, once, and then it goes on if nothing keeps it. Safe to run again at any point, and as its agent
    comes back: a call is claimed before it's made, and one whose maker died is never made again."""
    while True:
        async with deps.sessionmaker() as db:
            found = await core.locked(db, turn_id)
            if found is None or found[0].state not in local_turn_waits.WITHOUT_AN_AGENT:
                return
            turn, run = found
            if not await core.requester_is_there(db, turn):
                left = run.id
                break
            reporter = RunReporter(deps.sessionmaker, deps.bus, run.org_id, run.thread_id, run.id)
            asked = _Asked(deps, db, turn, run, reporter)
            step = await asked.make_an_approved_call()
            if step is None:
                await local_turn_waits.settled(db, turn, utcnow())
            else:
                await local_turn_waits.waits_for_its_call(db, turn, utcnow())
            await db.commit()
            wake = [turn.thread_id, *([turn.desktop_id] if turn.desktop_id else [])]
        for key in wake:
            deps.bus.announce(key)
        if step is None:
            return
        if isinstance(step, _ToRun):
            with suppress(NeedsAttention):  # it may have been done: the record says so, and its agent checks
                await tool_pipeline.run_started(step.deps, step.call)
    await deps.stop_as_left(left)  # once its locks are let go


@dataclass(frozen=True)
class _ToRun:
    call: StartedCall
    deps: ExecuteDeps


@dataclass(frozen=True)
class _Asked:
    """One ask about a call, under the turn's lock."""

    deps: ToolDeps
    db: AsyncSession
    turn: LocalTurn
    run: Run
    reporter: RunReporter
    moves_files: bool = False

    async def _tools(self) -> toolset.Toolset:
        return await _toolset(self.deps, self.db, self.run, moves_files=self.moves_files)

    async def next_step(self, body: ToolCallIn) -> ToolCallAnswer | _ToRun:
        meant = local_tools.unwrapped(body.name, body.arguments)
        if meant is None:
            return _done(local_tools.USE_TOOL_NEEDS, failed=True)
        name, arguments = meant
        # Looking things up changes nothing and reads only what the bot has: no approval, no record.
        if name == FIND_TOOLS:
            tools = await self._tools()
            return _done(local_tools.find(tools, str(arguments.get("query", ""))))
        if name == READ_SKILL:
            return await self._read_skill(arguments)
        if name == read_result.READ_RESULT:
            text, failed = await read_result.read(self.db, self.run.id, await self._tools(), arguments)
            return _done(text, failed=failed)
        if name == lesson_tool.TELL_LESSON:
            text, failed = await lesson_tool.pass_on(self.db, self.run.id, arguments)
            return _done(text, failed=failed)
        tool_call_id = local_turn_service.botdesk_call_id(body.call_id)
        before = await local_turn_record.told_before(self.db, self.turn, tool_call_id)
        recorded = before or await tool_execution_service.find(self.db, self.run.id, tool_call_id)
        if recorded is not None and recorded.execution.status == "waiting_approval":
            return self._waits_for_approval(recorded)
        if recorded is not None and before is None and _handed_off(recorded.execution):
            return await self._teammates_answer(recorded.execution)
        tools = await self._tools()
        if recorded is None:
            prepared = await self._prepare(ToolCallRequest(id=tool_call_id, name=name, args=arguments), tools)
            args_hash = tool_execution_service.args_hash(prepared.args)
            before = await local_turn_record.earlier_call(self.db, self.turn, prepared.tool_name, args_hash)
            if before is None:
                recorded = await self._record(prepared, tools)
            else:
                local_turn_record.tell(self.turn, tool_call_id, before)
        if before is not None:
            return await self._made_before(before, tools)
        assert recorded is not None
        match recorded.execution.status:
            case "waiting_approval":
                return self._waits_for_approval(recorded)
            case "ready":
                return await self._start(recorded.execution, tools)
            case "started":
                return await self._still_running(recorded.execution, tools)
            case _:
                return self._how_it_ended(recorded, tools)

    async def make_an_approved_call(self) -> ToolCallAnswer | _ToRun | None:
        """The oldest of the turn's calls that a person approved and nobody made yet. None: there's none."""
        for call in await local_turn_record.unfinished_calls(self.db, self.turn):
            if call.status == "ready":
                return await self._start(call, await self._tools())
        return None

    async def _read_skill(self, arguments: dict[str, Any]) -> ToolCallAnswer:
        """One of the bot's skills (ADR 0025), as the graph's `read_skill` reads it."""
        name = str(arguments.get("name", "")).strip()
        file = str(arguments.get("file") or "").strip() or None
        found = await skill_service.read(self.db, self.run.bot_id, name, file)
        if found is None:
            skills = await skill_service.cards_of_bot(self.db, self.run.bot_id)
            return _done(not_found_text(name, file, [skill.name for skill in skills]), failed=True)
        return _done(read_text(name, file, found.contents, found.other_files))

    def _waits_for_approval(self, recorded: Recorded) -> ToolCallAnswer:
        since = recorded.approval.created_at if recorded.approval else recorded.execution.created_at
        return self._waits("approval", since)

    def _waits(self, waiting_for: Literal["approval", "teammate"], since: datetime) -> ToolCallAnswer:
        park = local_turn_waits.may_park(self.turn, since, self.deps.settings)
        return ToolCallAnswer(status="pending", waiting_for=waiting_for, park=park)

    async def _made_before(self, before: Recorded, tools: toolset.Toolset) -> ToolCallAnswer:
        """The agent made this very call before it was stopped, and makes it again: it hears what came of it."""
        call = before.execution
        if _handed_off(call):
            answer = await self._teammates_answer(call)
        elif call.status == "started":
            answer = await self._still_running(call, tools)
        else:
            answer = self._how_it_ended(before, tools)
        if answer.status != "done":
            return answer
        return answer.model_copy(update={"text": f"{MADE_BEFORE}\n\n{answer.text or ''}"})

    async def _prepare(self, request: ToolCallRequest, tools: toolset.Toolset) -> PreparedCall:
        """Validate, classify and ask the policy, as the graph's `prepare_call` does."""
        level, capped = await self._level()
        return tool_pipeline.prepare(
            tools,
            request,
            level=level,
            tainted=self.run.tainted,
            connections=tools.connections,
            capped_by_ceiling=capped,
            has_read=self.turn.has_read,
        )

    async def _record(self, prepared: PreparedCall, tools: toolset.Toolset) -> Recorded:
        """Save the decision, and ask for the approval it needs."""
        recorded = await tool_pipeline.record(
            self.db,
            self._run_ref(),
            prepared,
            tainted=self.run.tainted,
            approval_expiry=timedelta(hours=self.deps.settings.approval_expiry_hours),
            local_turn_id=self.turn.id,
        )
        if recorded.approval is not None:
            view = await approval_service.view_by_id(self.db, recorded.approval.id)
            data = {"approval": approval_service.approval_json(view, tools.registry)}
            self.reporter.add(self.db, "approval_requested", data)
            await self.deps.tell(self.db, "approval", recorded.approval.id, self.run.org_id)
        elif prepared.decision in ("deny", "invalid"):
            self._say_finished(recorded.execution, "denied" if prepared.decision == "deny" else "failed")
        return recorded

    async def _start(self, call: ToolExecution, tools: toolset.Toolset) -> ToolCallAnswer | _ToRun:
        """Claim a call that may run now. One a person approved meets the policy again first, as
        everywhere: the organization's ceiling may have dropped while it waited."""
        if call.decision == "ask":
            level, _ = await self._level()
            policy = tool_pipeline.recheck_after_approval(level, cast("RiskClass", call.risk), tainted=self.run.tainted)
            if policy is not None:
                refusal = tool_pipeline.lowered_ceiling_refusal(level, policy.risk)
                trace = f" · after approval: {policy.trace}"
                await tool_execution_service.refuse_approved(self.db, call.id, error=refusal, trace=trace)
                self._say_finished(call, "denied", refusal)
                return _done(refusal, failed=True)
        if call.tool_name == HANDOFF_TOOL:
            return await self._hand_off(call)
        started = await tool_pipeline.start(self.db, self.reporter, call)
        if started is None:
            return ToolCallAnswer(status="pending", waiting_for="running")
        run_deps = ExecuteDeps(
            sessionmaker=self.deps.sessionmaker,
            tools=tools,
            reporter=self.reporter,
            run=self._run_ref(),
            timeout_seconds=self.deps.settings.tool_timeout_seconds,
            access=self.deps.access,
            connection_ids=tools.connection_ids,
        )
        return _ToRun(started, run_deps)

    async def _hand_off(self, call: ToolExecution) -> ToolCallAnswer:
        """`team.handoff` (ADR 0014): the task, its child run with its job, and the message with its card, in
        this transaction. The run goes on waiting for the desktop, so the child may run in the same chat.
        Every call gets a message of its own: the turn's reply is still being written, and is saved after.
        A teammate handed work by an agent that has read its member's computer asks before it sends anything
        out, as that agent does: the task could carry what was read (ADR 0042)."""
        level, _ = await self._level()
        outcome = await task_service.hand_off(
            self.db,
            parent_run_id=self.run.id,
            tool_call_id=call.tool_call_id,
            args=HandoffArgs.model_validate(call.args),
            message_id=uuid.uuid5(self.turn.id, call.tool_call_id),
            reply_text="",
            exclude_execution_ids=await tool_execution_service.execution_ids(self.db, self.run.id),
            level=level,
            tainted=self.run.tainted,
            settings=self.deps.settings,
            has_read=self.turn.has_read,
        )
        if isinstance(outcome, task_service.Refused):
            await tool_execution_service.settle(self.db, call.id, error=outcome.message)
            return _done(tool_pipeline.failure(outcome.message).text, failed=True)
        if outcome.created and outcome.child is not None:
            await self.deps.start_runs(self.db, [outcome.child])
        await tool_execution_service.settle(self.db, call.id, result=handoff_result(outcome.task))
        return await self._teammates_answer(call)

    async def _teammates_answer(self, call: ToolExecution) -> ToolCallAnswer:
        """The task's result once its teammate finished, as another bot's output; until then the call waits."""
        result = await task_service.result_of_call(self.db, self.run.id, call.tool_call_id)
        if result is None:
            return self._waits("teammate", call.created_at)
        return _done(results_text([result]), failed=result["status"] != "done")

    async def _still_running(self, call: ToolExecution, tools: toolset.Toolset) -> ToolCallAnswer:
        """Another request runs it, until its time is up: then that request died (or its server did), and
        nobody can tell what became of the call. It's never run again."""
        if call.error:  # it may have been done, and its agent was told so
            return _done(call.error, failed=True)
        tool = tools.registry.get(call.tool_name)
        default = self.deps.settings.tool_timeout_seconds
        limit = tool_pipeline.time_limit(tool, default) if tool else default
        started_at = as_utc(call.started_at or call.created_at)
        if utcnow() < started_at + timedelta(seconds=limit + GRACE_SECONDS):
            return ToolCallAnswer(status="pending", waiting_for="running")
        await tool_execution_service.note_unknown_outcome(self.db, call.id, error=core.NOT_KNOWN)
        self._say_finished(call, "unknown", core.NOT_KNOWN)
        return _done(core.NOT_KNOWN, failed=True)

    def _how_it_ended(self, recorded: Recorded, tools: toolset.Toolset) -> ToolCallAnswer:
        """The answer of a call that ended, again: exactly what a model would read."""
        call = recorded.execution
        if call.status == "succeeded":
            tool = tools.registry.get(call.tool_name)
            # A tool that's gone can't say whether its answers come from outside: then they do.
            untrusted = tool is None or tool.spec.untrusted_output
            answer = tool_pipeline.success(
                call.tool_name, call.result or {}, untrusted=untrusted, call_id=call.tool_call_id
            )
            return _done(answer.text)
        decided = approval_service.resume_answer(recorded.approval.status) if recorded.approval else None
        if decided is not None and not decided["approved"]:
            return _done(str(decided["message"]), failed=True)
        error = call.error or "Not done."
        ran = call.started_at is not None
        if not ran:
            return _done(error, failed=True)
        untrusted = tool_pipeline.reads_outside_text(tools.registry.get(call.tool_name))
        again = tool_pipeline.failure(error, tool_name=call.tool_name, untrusted=untrusted)
        return _done(again.text, failed=True)

    def _say_finished(self, call: ToolExecution, status: str, why: str | None = None) -> None:
        if is_team_tool(call.tool_name):  # its handoff card is what people see
            return
        event = finished_event(call.id, call.tool_name, error=why or call.error, status=status)
        self.reporter.add(self.db, "tool_finished", event)

    async def _level(self) -> tuple[SecurityLevel, bool]:
        """The run's level now, and whether the organization's ceiling sets it. Fails closed."""
        now = await run_service.bot_now(self.db, self.run.id)
        if now is None:
            return "read-only", False
        return now.security_level, looser_than(now.own_security_level, now.security_level)

    def _run_ref(self) -> RunRef:
        run = self.run
        return RunRef(run_id=run.id, org_id=run.org_id, thread_id=run.thread_id, bot_id=run.bot_id)


async def _toolset(deps: ToolDeps, db: AsyncSession, run: Run, *, moves_files: bool = False) -> toolset.Toolset:
    """The run's tools now, less those a local turn can't use here. `moves_files`: with the two that only work
    when the app on the computer does its half."""
    tools = await toolset.load(db, deps.registry, run.id, deps.mcp, settings=deps.settings, on_a_computer=moves_files)
    tools = tools.only(lambda tool: tool.name != WEB_HELPERS)  # these agents have helpers of their own (ADR 0047)
    if deps.settings.worker_mode == "separate":
        # A bot's browser lives in the process that opened it, and one bot's calls may reach several.
        return tools.without({BROWSER_PLUGIN_ID})
    return tools


def _handed_off(call: ToolExecution) -> bool:
    return call.tool_name == HANDOFF_TOOL and call.status == "succeeded"


def _done(text: str, *, failed: bool = False) -> ToolCallAnswer:
    return ToolCallAnswer(status="done", text=text, is_error=failed)
