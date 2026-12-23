"""Handing tasks to teammates (ADR 0014): the handoff, the message that shows it, and waiting for
the tasks to end."""

import json
import uuid
from typing import Any

from langchain_core.messages import (
    HumanMessage,
    message_to_dict,
)
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from src.models.task import Task
from src.plugins.team import HandoffArgs
from src.runtime.graph.context import _security_level
from src.runtime.graph.deps import RunDeps
from src.runtime.graph.state import RunState
from src.runtime.graph.tool_calls import refuse_while_correcting
from src.runtime.plans import plan_part
from src.runtime.prompt import (
    results_text,
)
from src.services import (
    task_service,
    tool_execution_service,
)
from src.services.task_service import Refused


async def hand_off(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """`team.handoff`: the task, its child run and the child's job, the handoff message (or its new
    card) and the call's `succeeded` record, all in one transaction (ADR 0014 §4). A refused
    handoff marks the call `failed` and makes nothing. Safe to run twice: a call already recorded
    `succeeded` returns its result, and the task's idempotency key finds the task."""
    deps = runtime.context
    call = state["call"]
    if refused := await refuse_while_correcting(state, deps):
        return {"call": refused}
    execution_id = uuid.UUID(call["executionId"])
    async with deps.sessionmaker() as db:
        row = await tool_execution_service.get(db, execution_id)
        if row is None:
            raise RuntimeError(f"Tool execution {execution_id} is missing")
        if row.status in ("failed", "denied"):
            return {"call": {**call, "result": f"The tool failed: {row.error or 'not done.'}"}}
        if row.status == "succeeded":
            result = row.result or {}
        else:
            outcome = await task_service.hand_off(
                db,
                parent_run_id=deps.run_id,
                tool_call_id=row.tool_call_id,
                args=HandoffArgs.model_validate(row.args),
                message_id=uuid.UUID(state["reply_message_id"]),
                reply_text=state.get("reply", ""),
                exclude_execution_ids=state.get("shown_execution_ids", []),
                level=_security_level(state),
                tainted=state.get("tainted", False),
                settings=deps.settings,
            )
            if isinstance(outcome, Refused):
                await tool_execution_service.settle(db, execution_id, error=outcome.message)
                await db.commit()
                return {"call": {**call, "result": f"The tool failed: {outcome.message}"}}
            if outcome.created and outcome.child is not None:
                await deps.start_runs(db, [outcome.child])
            result = handoff_result(outcome.task)
            await tool_execution_service.settle(db, execution_id, result=result)
            await db.commit()
    deps.reporter.announce()
    task_ids = state.get("handoff_task_ids", [])
    task_id = str(result.get("taskId", ""))
    return {
        "call": {**call, "result": json.dumps(result, ensure_ascii=False)},
        "handoff_task_ids": task_ids if not task_id or task_id in task_ids else [*task_ids, task_id],
    }


def handoff_result(task: Task) -> dict[str, Any]:
    """What the model reads when a handoff is made (or, run again, what became of it)."""
    name, handle = task.to_bot_name or "your teammate", task.to_bot_handle or "teammate"
    if task.status == "failed":
        return {"taskId": str(task.id), "bot": f"@{handle}", "status": task.status, "note": task.error or "It failed."}
    return {
        "taskId": str(task.id),
        "bot": f"@{handle}",
        "status": task.status,
        "note": (
            f"Handed off to {name} (@{handle}). Their result will come back to you when they finish; "
            "you don't need to wait or check."
        ),
    }


async def save_progress(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """Before pausing for tasks: (re)write the handoff message with every card of this step (a
    call after the first handoff may have added one). Writing it twice is harmless."""
    deps = runtime.context
    shown = state.get("shown_execution_ids", [])
    async with deps.sessionmaker() as db:
        await task_service.save_segment(
            db,
            run_id=deps.run_id,
            message_id=uuid.UUID(state["reply_message_id"]),
            reply_text=state.get("reply", ""),
            exclude_execution_ids=shown,
            plan=plan_part(plan) if (plan := state.get("plan")) else None,
        )
        now_shown = await tool_execution_service.execution_ids(db, deps.run_id)
        await db.commit()
    deps.reporter.announce()
    return {"shown_execution_ids": [*shown, *(id_ for id_ in now_shown if id_ not in shown)]}


def wait_for_tasks(state: RunState) -> RunState:
    """Pause until every task handed off in this step has ended. RULE: nothing else happens here
    (like `approval_gate`). The answer is `task_service.resume_answer`: the results, read next as
    other bots' output, and whether any child read outside text."""
    answer = interrupt({"taskIds": state.get("handoff_task_ids", [])})
    results = HumanMessage(content=results_text(list(answer.get("tasks", []))))
    return {
        "turns": [*state.get("turns", []), message_to_dict(results)],
        "handoff_task_ids": [],
        "reply": "",  # the next step writes a new message
        "reply_message_id": "",
        "tainted": state.get("tainted", False) or bool(answer.get("tainted")),
    }
