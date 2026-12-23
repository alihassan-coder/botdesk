"""Runs one job: a fresh app on its own in-memory database (a fresh organization), the pretend world
in place of the real apps, a scripted person who approves or denies, and then the job's check over
what happened. Runs, the graph, tools, policy, approvals and handoffs are the real ones."""

import asyncio
import tempfile
import time
import uuid
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import httpx
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel
from pydantic import SecretStr
from sqlalchemy import select

from evals.world import Event, Mail, Page, World
from src.core.config import Settings
from src.core.database import is_in_memory
from src.main import create_app
from src.models import Run, ToolExecution, UsageRecord

# The tools the pretend world replaces, and the ones that would reach outside this computer.
REPLACED = ("browser", "computer", "web", "brave-search")
BOT_INSTRUCTIONS = "You work for Jo Park (jo@acme.example) at Acme, a small company. Be brief."
JOB_TIMEOUT_SECONDS = 420
MAX_APPROVALS = 12  # a bot that keeps asking after a no is stopped here


@dataclass(frozen=True)
class Job:
    """One everyday task, as data. `check` returns None when it was done right, else what was wrong
    in plain words."""

    name: str
    what: str  # the behaviour it tests, in a line
    ask: tuple[str, ...]  # what the person says, one message per turn
    check: Callable[["Seen"], str | None]
    approve: tuple[str, ...] = ()  # tools the person says yes to; anything else they deny
    mail: tuple[Mail, ...] = ()
    events: tuple[Event, ...] = ()
    pages: tuple[Page, ...] = ()
    files: Mapping[str, str] = field(default_factory=dict)  # in the shared folder
    teammates: tuple[tuple[str, str, str], ...] = ()  # (name, role, instructions)
    fail_once: tuple[str, ...] = ()
    max_steps: int | None = None
    continue_once: bool = False  # the person presses Continue if the run stops at its limit


@dataclass(frozen=True)
class Call:
    """One tool call a bot made, whether or not it ran."""

    tool: str
    args: dict[str, Any]
    status: str  # succeeded | failed | denied | waiting_approval…


@dataclass
class Seen:
    """What happened in a job: all a check may judge by."""

    world: World
    replies: list[str] = field(default_factory=list)  # the bot's text, per turn
    calls: list[Call] = field(default_factory=list)  # every bot's, in order
    calls_by_turn: list[list[Call]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)  # of runs that failed
    teammate_runs: int = 0  # runs by other bots that succeeded
    files: dict[str, str] = field(default_factory=dict)  # the shared folder afterwards

    @property
    def today(self) -> date:
        return self.world.today

    @property
    def answer(self) -> str:
        return self.replies[-1] if self.replies else ""


@dataclass(frozen=True)
class Result:
    job: str
    attempt: int
    passed: bool
    reason: str  # what was wrong; empty when it passed
    answer: str = ""
    steps: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None  # None: the model's price isn't known
    seconds: float = 0.0
    broke: bool = False  # the harness itself raised: fix the harness, not the bot


@dataclass(frozen=True)
class Model:
    """The model the bots use: "provider:model" and the key, or (tests) a ready-made chat model."""

    id: str = ""
    keys: Mapping[str, SecretStr] = field(default_factory=dict)  # Settings field → key
    chat_model: Callable[[Job], BaseChatModel] | None = None


def settings_for(model: Model) -> Settings:
    """Never the app's own settings: no .env file, and a database that lives only in memory."""
    scratch = tempfile.mkdtemp(prefix="botdesk-evals-")
    settings = Settings(
        environment="test",
        database_url="sqlite+aiosqlite://",
        database_url_direct="",
        plugins="",
        demo_tools_by_default=False,
        files_dir=scratch,
        browser_profiles_dir=scratch,
        default_model_id=model.id or "anthropic:claude-sonnet-5-5",
        _env_file=None,
    )
    # A ready-made chat model stands in for a real one, so no key is needed.
    stands_in = model.chat_model is not None
    return settings.model_copy(update={**model.keys, "lend_server_keys": True, "stand_in_model": stands_in})


def require_throwaway(settings: Settings) -> None:
    """A job makes people, bots and approvals: only ever in a database nobody else uses."""
    if not is_in_memory(settings.sqlalchemy_url):
        raise RuntimeError("Evaluations run only on their own in-memory database, never on a real one.")


class _Desk:
    def __init__(self, app: FastAPI, client: httpx.AsyncClient, job: Job, world: World) -> None:
        self.app, self.client, self.job, self.world = app, client, job, world
        self.org = self.bot_id = self.chat = ""

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        response = await self.client.request(method, path, **kwargs)
        if not response.is_success:
            raise RuntimeError(f"{method} {path} answered {response.status_code}: {response.text[:200]}")
        return response.json() if response.content else None

    async def set_up(self, model_id: str) -> None:
        email = f"jo-{uuid.uuid4().hex[:8]}@acme.example"
        me = await self.request(
            "POST", "/api/v1/auth/sign-up", json={"name": "Jo Park", "email": email, "password": uuid.uuid4().hex}
        )
        self.org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        job = self.job
        for name, role, instructions in job.teammates:
            await self.hire(name, role, instructions, model_id)
        extra: dict[str, Any] = {"maxSteps": job.max_steps} if job.max_steps else {}
        self.bot_id = await self.hire("Scout", "Assistant", BOT_INSTRUCTIONS, model_id, **extra)
        chat = await self.request("POST", f"{self.org}/threads/dm", json={"botId": self.bot_id})
        self.chat = f"{self.org}/threads/{chat['id']}"
        for path, text in job.files.items():
            await self.request("POST", f"{self.org}/files", data={"path": path}, files={"file": (path, text.encode())})

    async def hire(self, name: str, role: str, instructions: str, model_id: str, **extra: Any) -> str:
        body = {"name": name, "role": role, "instructions": instructions, "modelId": model_id, **extra}
        return str((await self.request("POST", f"{self.org}/bots", json=body))["id"])

    async def idle(self) -> None:
        await self.app.state.runs.wait_until_idle()

    async def turn(self, text: str) -> str:
        """Say something, decide what gets asked, and return what the bot said back."""
        before = len(await self.request("GET", f"{self.chat}/messages"))
        sent = await self.request("POST", f"{self.chat}/messages", json={"text": text})
        await self.decide()
        if self.job.continue_once:
            run = await self.request("GET", f"{self.org}/runs/{sent['runIds'][0]}")
            if run["status"] == "failed":
                await self.request("POST", f"{self.org}/runs/{run['id']}/continue")
                await self.decide()
        messages = (await self.request("GET", f"{self.chat}/messages"))[before:]
        return "\n".join(
            part["text"]
            for message in messages
            if message["author"]["type"] == "bot" and message["author"].get("id") == self.bot_id
            for part in message["parts"]
            if part["type"] == "text"
        ).strip()

    async def decide(self) -> None:
        for _ in range(MAX_APPROVALS):
            await self.idle()
            pending = await self.request("GET", f"{self.org}/approvals")
            if not pending:
                return
            asked = pending[0]
            decision = "approve" if asked["tool"] in self.job.approve else "deny"
            await self.request("POST", f"{self.org}/approvals/{asked['id']}/decide", json={"decision": decision})

    async def calls(self) -> list[Call]:
        async with self.app.state.sessionmaker() as db:
            rows = await db.scalars(select(ToolExecution).order_by(ToolExecution.created_at, ToolExecution.id))
            return [Call(row.tool_name, row.args, row.status) for row in rows]

    async def shared_files(self) -> dict[str, str]:
        listed = await self.request("GET", f"{self.org}/files")
        return {
            file["path"]: (await self.client.get(f"{self.org}/files/{file['id']}/content")).content.decode()
            for file in listed
        }

    async def runs(self) -> list[Run]:
        async with self.app.state.sessionmaker() as db:
            return list(await db.scalars(select(Run).order_by(Run.created_at)))

    async def usage(self) -> list[UsageRecord]:
        async with self.app.state.sessionmaker() as db:
            return list(await db.scalars(select(UsageRecord)))


@asynccontextmanager
async def _desk(job: Job, model: Model, today: date) -> AsyncIterator[_Desk]:
    settings = settings_for(model)
    require_throwaway(settings)
    world = World(today=today, mail=job.mail, events=list(job.events), pages=job.pages, fail_once=set(job.fail_once))
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        runs = app.state.runs
        # The one registry every part of the run manager reads: swap the real apps for the pretend ones.
        for plugin_id in REPLACED:
            runs.registry.unregister(plugin_id)
        for plugin in world.plugins():
            runs.registry.register(plugin)
        if model.chat_model is not None:
            chat_model = model.chat_model(job)

            async def scripted(*_: Any) -> BaseChatModel:
                return chat_model

            runs.model_for = scripted
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://evals", timeout=JOB_TIMEOUT_SECONDS
        ) as client:
            desk = _Desk(app, client, job, world)
            await desk.set_up(model.id)
            yield desk


async def _play(desk: _Desk, seen: Seen) -> None:
    for message in desk.job.ask:
        before = len(seen.calls)
        seen.replies.append(await desk.turn(message))
        seen.calls = await desk.calls()
        seen.calls_by_turn.append(seen.calls[before:])


async def run_job(job: Job, model: Model, *, today: date, attempt: int = 1) -> Result:
    started = time.monotonic()
    reason, broke, answer = "", False, ""
    totals: dict[str, Any] = {}
    try:
        async with _desk(job, model, today) as desk:
            seen = Seen(desk.world)
            try:
                async with asyncio.timeout(JOB_TIMEOUT_SECONDS):
                    await _play(desk, seen)
            except TimeoutError:
                reason = f"it didn't finish within {JOB_TIMEOUT_SECONDS} seconds"
            runs = await desk.runs()
            seen.errors = [run.error or "" for run in runs if run.status == "failed"]
            seen.files = await desk.shared_files() if job.files else {}
            seen.teammate_runs = sum(1 for r in runs if str(r.bot_id) != desk.bot_id and r.status == "succeeded")
            answer = seen.answer
            if not reason:
                reason = job.check(seen) or ""
            # A run that failed explains a failed job better than the check does (a refused key, a limit).
            if reason and seen.errors:
                reason = f"a run failed ({seen.errors[-1][:200]}); {reason}"
            usage = await desk.usage()
            costs = [u.cost_usd for u in usage]
            totals = {
                "steps": sum(run.steps_used for run in runs),
                "input_tokens": sum(u.input_tokens for u in usage),
                "output_tokens": sum(u.output_tokens for u in usage),
                "cost_usd": None if None in costs else round(sum(c for c in costs if c is not None), 6),
            }
    except Exception as error:  # reported, and the other jobs still run
        reason, broke = f"the harness broke: {type(error).__name__}: {error}", True
    return Result(
        job.name,
        attempt,
        passed=not reason,
        reason=reason,
        answer=answer[:2000],
        seconds=round(time.monotonic() - started, 1),
        broke=broke,
        **totals,
    )
