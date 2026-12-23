"""What a run is given to work with: the database, the reporter, its limits, the model."""

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from langchain_core.language_models import BaseChatModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import Settings
from src.models.run import Run
from src.plugins.registry import ToolRegistry
from src.runtime.chat_model import (
    ModelPrice,
)
from src.runtime.checking.choose import Checkers
from src.runtime.limits import RunLimits
from src.runtime.memory import MemoryService
from src.runtime.reporter import RunReporter
from src.runtime.tool_access import ToolAccessProvider
from src.services.default_model import LocalAgents
from src.services.mcp_server_service import McpRuntime
from src.services.picture_service import Pictures
from src.services.tool_execution_service import RunRef


@dataclass(frozen=True)
class RunDeps:
    """Everything the nodes use that isn't state. Passed in per run, never saved in checkpoints."""

    run_id: uuid.UUID
    org_id: uuid.UUID
    bot_id: uuid.UUID
    thread_id: uuid.UUID
    limits: RunLimits
    started_at: float  # time.monotonic() when this stretch of the run started
    sessionmaker: async_sessionmaker[AsyncSession]
    reporter: RunReporter
    memory: MemoryService
    model_for: Callable[[str], Awaitable[BaseChatModel]]  # model id → chat model (requester's key, else org's)
    price_for: Callable[[str], Awaitable[ModelPrice]]  # model id → its price, for budgets and usage
    # The model of a bot without one of its own, for the run's requester; None: there's nothing to use.
    # Which of their own local agents may be it: none after the run's first step (ADR 0033).
    default_model: Callable[[LocalAgents], Awaitable[str | None]]
    in_background: Callable[[Coroutine[Any, Any, None]], None]
    # Work that must finish even if the run is stopped or the API shuts down (usage records):
    # it runs as its own tracked task, and the run waits for it without being able to cancel it.
    unstoppable: Callable[[Coroutine[Any, Any, None]], Awaitable[None]]
    registry: ToolRegistry  # every loaded tool; a run gets only its toolset's (`_toolset`)
    tool_timeout_seconds: float
    approval_expiry: timedelta
    settings: Settings  # the hop limit and run limits for runs a reply's @mentions start
    # Defers the runs' jobs in the given transaction (`RunManager.start`), before it commits.
    start_runs: Callable[[AsyncSession, list[Run]], Awaitable[None]]
    # Tools' `ctx.http` and `ctx.connection` (ADR 0010). None: tools get no web access.
    tool_access: ToolAccessProvider | None = None
    # Talking to the organization's MCP servers (ADR 0012). None: MCP tools aren't offered.
    mcp: McpRuntime | None = None
    # `Run.has_read`: its work may hold what a local agent read on its member's computer (ADR 0042).
    has_read: bool = False
    # Reads the pictures a model call shows (ADR 0018). None: models are told about them only.
    pictures: Pictures | None = None
    # Who may check the work a model did (ADR 0041), best first. None: nobody.
    checkers: Checkers | None = None
    # The run's helpers (ADR 0047) take turns with it on a database that has one connection (`graph/helpers.py`).
    one_connection: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def run_ref(self) -> RunRef:
        return RunRef(run_id=self.run_id, org_id=self.org_id, thread_id=self.thread_id, bot_id=self.bot_id)
