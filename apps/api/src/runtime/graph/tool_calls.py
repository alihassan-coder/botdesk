"""A tool call through the pipeline: prepared and decided, approved by a person where it must be,
checked again, run at most once, and answered; reads the model asked for together run at once."""

import asyncio
import uuid
from dataclasses import replace
from typing import Any, cast

from botdesk_plugin_sdk import RiskClass
from langchain_core.messages import (
    ToolMessage,
    message_to_dict,
)
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import Run, ToolExecution
from src.plugins.follow_ups import SET_FOLLOW_UP
from src.plugins.team import HANDOFF_TOOL, is_team_tool
from src.plugins.web import WEB_HELPERS
from src.runtime import loop_guard, tool_pipeline, toolset
from src.runtime.graph.context import _level_now, _openings, _toolset
from src.runtime.graph.correcting import TOO_LATE, is_correcting
from src.runtime.graph.deps import RunDeps
from src.runtime.graph.routing import _route_of
from src.runtime.graph.state import CallState, RunState
from src.runtime.tool_pipeline import ToolCallRequest, finished_event
from src.services import (
    tool_execution_service,
)

_THE_GRAPHS_OWN = (HANDOFF_TOOL, WEB_HELPERS)  # tools with nodes of their own


async def prepare_call(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """Validate, classify, ask the policy, and save the decision. No tool runs here."""
    deps = runtime.context
    first, *rest = state["pending_calls"]
    if is_correcting(state):  # nothing to record and nobody to ask: it won't be done
        refused: CallState = {"toolCallId": first["id"], "tool": first["name"], "decision": "deny", "refusal": TOO_LATE}
        return {"pending_calls": rest, "call": refused}
    tainted = state.get("tainted", False)
    request = ToolCallRequest(id=first["id"], name=first["name"], args=dict(first.get("args") or {}))
    tools = await _toolset(deps)
    async with deps.sessionmaker() as db:
        level, capped = await _level_now(state, deps, db)
        prepared = tool_pipeline.prepare(
            tools,
            request,
            level=level,
            tainted=tainted,
            connections=tools.connections,
            capped_by_ceiling=capped,
            has_read=deps.has_read,
            openings=_openings(state, deps) if tainted else None,
        )
        recorded = await tool_pipeline.record(
            db, deps.run_ref, prepared, tainted=tainted, approval_expiry=deps.approval_expiry
        )
        execution = recorded.execution
        # Core tools (`team.handoff`) send no tool events: the handoff card is what people see.
        if recorded.created and execution.decision in ("deny", "invalid") and not is_team_tool(execution.tool_name):
            status = "denied" if execution.decision == "deny" else "failed"
            event = finished_event(execution.id, execution.tool_name, error=execution.error, status=status)
            deps.reporter.add(db, "tool_finished", event)
        await db.commit()
    deps.reporter.announce()
    call: CallState = {
        "toolCallId": request.id,
        "tool": execution.tool_name,
        "executionId": str(execution.id),
        "decision": execution.decision,
        "approvalId": str(recorded.approval.id) if recorded.approval else None,
        "refusal": execution.error,
    }
    return {"pending_calls": rest, "call": call, "given_opened": state.get("given_opened", 0) + prepared.given_opened}


async def run_reads(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """Multitasking: the reads the model asked for together (two or more, first in the step's calls)
    run at the same time, through the same pipeline as one call (validated, decided, recorded, run at
    most once), and their answers reach the model in the order it asked. Only calls that run without
    asking and only read: anything that asks, writes or sends goes one at a time (`prepare_call`).
    Fewer than two such calls: nothing happens here (`read_together` false) and they go one at a time."""
    if is_correcting(state):
        return {"read_together": False}  # `prepare_call` refuses them, one at a time
    deps = runtime.context
    tainted = state.get("tainted", False)
    tools = await _toolset(deps)
    reads: list[tuple[dict[str, Any], tool_pipeline.PreparedCall]] = []
    openings = _openings(state, deps) if tainted else None
    opened = 0  # of the addresses the run was given, by the calls before this one
    async with deps.sessionmaker() as db:
        level, capped = await _level_now(state, deps, db)
        for pending in state["pending_calls"]:
            if _route_of(pending, state) != "prepare_call":
                break
            request = ToolCallRequest(id=pending["id"], name=pending["name"], args=dict(pending.get("args") or {}))
            prepared = tool_pipeline.prepare(
                tools,
                request,
                level=level,
                tainted=tainted,
                connections=tools.connections,
                capped_by_ceiling=capped,
                has_read=deps.has_read,
                openings=replace(openings, left=openings.left - opened) if openings else None,
            )
            if prepared.decision != "auto" or prepared.risk != "read" or prepared.tool_name in _THE_GRAPHS_OWN:
                break
            reads.append((pending, prepared))
            opened += prepared.given_opened
        if len(reads) < 2:
            return {"read_together": False}
        recorded = [
            await tool_pipeline.record(
                db, deps.run_ref, prepared, tainted=tainted, approval_expiry=deps.approval_expiry
            )
            for _, prepared in reads
        ]
        await db.commit()
    run_deps = _execute_deps(deps, tools)
    outcomes = await asyncio.gather(
        *(tool_pipeline.execute(run_deps, each.execution.id) for each in recorded), return_exceptions=True
    )
    for outcome in outcomes:  # every call has finished (or stopped) before one's error ends the step
        if isinstance(outcome, BaseException):
            raise outcome
    turns = state.get("turns", [])
    failures = state.get("failures_in_a_row", 0)
    for (pending, _), each, outcome in zip(reads, recorded, outcomes, strict=True):
        assert not isinstance(outcome, BaseException)
        failures = loop_guard.failures_in_a_row(failures, failed=outcome.failed)
        text = outcome.text
        if note := loop_guard.steering_note(turns, pending["id"], failures):
            text = f"{text}\n\n{note}"
        answer = ToolMessage(content=text, tool_call_id=pending["id"], name=each.execution.tool_name)
        turns = [*turns, message_to_dict(answer)]
    return {
        "pending_calls": state["pending_calls"][len(reads) :],
        "turns": turns,
        "failures_in_a_row": failures,
        "tainted": tainted or any(not isinstance(o, BaseException) and o.tainted for o in outcomes),
        "read_together": True,
        "given_opened": state.get("given_opened", 0) + opened,
    }


def approval_gate(state: RunState) -> RunState:
    """Pause until a person decides. RULE: nothing else happens here. On resume this node runs
    again from the top, and `interrupt` then returns the answer instead of pausing."""
    call = state["call"]
    answer = interrupt({"approvalId": call["approvalId"]})
    approved = bool(answer.get("approved"))
    return {"call": {**call, "decision": "approved" if approved else "denied", "refusal": answer.get("message")}}


async def recheck_call(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """An approved call meets the policy again before it runs: the organization's ceiling may have
    dropped while it waited. Still `ask` (or `auto`): the approval stands. `deny`: the call is
    refused (`denied`, never run), its tool line and the model say why, and the approval keeps the
    person's decision. Safe to run twice: only a call still `ready` is refused."""
    deps = runtime.context
    call = state["call"]
    if refused := await refuse_while_correcting(state, deps):
        return {"call": refused}
    async with deps.sessionmaker() as db:
        row = await tool_execution_service.get(db, uuid.UUID(call["executionId"]))
        if row is None or row.status != "ready":
            return {}  # gone, or already started: the next node deals with it
        level, _ = await _level_now(state, deps, db)
        risk = cast("RiskClass", row.risk)
        policy = tool_pipeline.recheck_after_approval(level, risk, tainted=state.get("tainted", False))
        if policy is None:
            return {}
        refusal = tool_pipeline.lowered_ceiling_refusal(level, policy.risk)
        if not await _refuse(db, deps, row, refusal, trace=f" · after approval: {policy.trace}"):
            return {}
    return {"call": {**call, "decision": "denied", "refusal": refusal}}


async def _refuse(db: AsyncSession, deps: RunDeps, row: ToolExecution, refusal: str, *, trace: str) -> bool:
    """`denied`, never run, and its tool line says why. False: the call had moved on already."""
    if not await tool_execution_service.refuse_approved(db, row.id, error=refusal, trace=trace):
        return False
    if not is_team_tool(row.tool_name):
        event = finished_event(row.id, row.tool_name, error=refusal, status="denied")
        deps.reporter.add(db, "tool_finished", event)
    await db.commit()
    deps.reporter.announce()
    return True


async def refuse_while_correcting(state: RunState, deps: RunDeps) -> CallState | None:
    """The call, refused, when the answer it belongs to was sent back (`correcting.py`). None: it may go on, or
    it had begun already, and then its record says what became of it."""
    call = state["call"]
    if not is_correcting(state):
        return None
    async with deps.sessionmaker() as db:
        row = await tool_execution_service.get(db, uuid.UUID(call["executionId"]))
        if row is None or not await _refuse(db, deps, row, TOO_LATE, trace=" · while correcting an answer"):
            return None
    return {**call, "decision": "denied", "refusal": TOO_LATE}


def _execute_deps(deps: RunDeps, tools: toolset.Toolset) -> tool_pipeline.ExecuteDeps:
    return tool_pipeline.ExecuteDeps(
        sessionmaker=deps.sessionmaker,
        tools=tools,
        reporter=deps.reporter,
        run=deps.run_ref,
        timeout_seconds=deps.tool_timeout_seconds,
        access=deps.tool_access,
        connection_ids=tools.connection_ids,
    )


async def execute_tool(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """Run the tool, at most once (the `tool_executions` record makes sure)."""
    deps = runtime.context
    call = state["call"]
    if refused := await refuse_while_correcting(state, deps):
        return {"call": refused}
    tools = await _toolset(deps)
    outcome = await tool_pipeline.execute(_execute_deps(deps, tools), uuid.UUID(call["executionId"]))
    update: RunState = {"call": {**call, "result": outcome.text, "failed": outcome.failed}}
    if outcome.tainted:
        update["tainted"] = True
    if call["tool"] == SET_FOLLOW_UP and not outcome.failed:
        async with deps.sessionmaker() as db:
            run = await db.get(Run, deps.run_id)
            update["quiet"] = run is not None and run.quiet  # nothing new: it ends here (`quiet_end`)
    return update


def finish_call(state: RunState) -> RunState:
    """Give the model the tool's answer (or why it didn't run). Every call gets one: providers
    reject a conversation where a tool call has no result."""
    call = state["call"]
    text = call.get("result") or call.get("refusal") or "Not done."
    failed = bool(call.get("failed")) or call.get("decision") in ("deny", "invalid")
    failures = loop_guard.failures_in_a_row(state.get("failures_in_a_row", 0), failed=failed)
    turns = state.get("turns", [])
    if note := loop_guard.steering_note(turns, call["toolCallId"], failures):
        text = f"{text}\n\n{note}"
    answer = ToolMessage(content=text, tool_call_id=call["toolCallId"], name=call["tool"])
    approvals = state.get("approval_ids", [])
    if (approval_id := call.get("approvalId")) and approval_id not in approvals:
        approvals = [*approvals, approval_id]
    return {
        "turns": [*turns, message_to_dict(answer)],
        "call": {},
        "approval_ids": approvals,
        "failures_in_a_row": failures,
    }
