"""A bot run traced to LangSmith (ADR 0023), on real Postgres: the run's stretch is one trace with
the graph's nodes, the model call and the tool step, named after the bot and grouped by chat."""

import uuid
from typing import Any

from langchain_core.tracers.base import BaseTracer
from langchain_core.tracers.schemas import Run

from tests.conftest import Postgres
from tests.runs.test_runs_postgres import _send
from tests.tools.test_approvals_postgres import _chat


class RecordingTracer(BaseTracer):
    """Keeps the finished traces instead of sending them to LangSmith."""

    def __init__(self) -> None:
        super().__init__()
        self.traces: list[Run] = []

    def _persist_run(self, run: Run) -> None:
        self.traces.append(run)


def _walk(run: Run) -> list[Run]:
    return [run, *(child for sub in run.child_runs for child in _walk(sub))]


async def test_a_run_of_an_organization_with_tracing_is_one_trace_with_its_steps(pg: Postgres) -> None:
    tracer = RecordingTracer()

    async def config_for(
        *, org_id: uuid.UUID, bot_id: uuid.UUID, thread_id: uuid.UUID, run_id: uuid.UUID
    ) -> dict[str, Any]:
        return {
            "callbacks": [tracer],
            "run_name": "Scout (BotDesk)",
            "tags": ["botdesk"],
            "metadata": {"botdesk_run_id": str(run_id), "thread_id": str(thread_id)},
        }

    pg.runs.tracing.config_for = config_for  # type: ignore[method-assign]
    org, thread = await _chat(pg.client)
    run_id = await _send(pg.client, thread, "/tool demo.current_time")
    await pg.runs.wait_until_idle()

    assert (await pg.client.get(f"{org}/runs/{run_id}")).json()["status"] == "succeeded"
    (trace,) = tracer.traces
    assert trace.name == "Scout (BotDesk)"
    assert "botdesk" in (trace.tags or [])
    assert trace.extra["metadata"]["botdesk_run_id"] == run_id
    assert trace.extra["metadata"]["thread_id"] == thread.rsplit("/", 1)[1]
    names = [step.name for step in _walk(trace)]
    assert "call_model" in names and "execute_tool" in names
    assert any(step.run_type == "llm" for step in _walk(trace))  # the model call itself
